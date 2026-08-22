# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
from __future__ import annotations

import contextlib
import datetime
import os
from collections.abc import Callable
from typing import cast

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.console import die

from .model import ArgoApplication
from .parser import JsonObject, parse_application_list

GROUP = "argoproj.io"
VERSION = "v1alpha1"
PLURAL = "applications"


class ArgoClient:
    custom: client.CustomObjectsApi
    apps: client.AppsV1Api
    core: client.CoreV1Api

    def __init__(self) -> None:
        self._load_config()

    def _load_config(self) -> None:
        try:
            context = os.environ.get("KUBE_CONTEXT")
            config.load_kube_config(context=context)
        except Exception as error:  # pragma: no cover - requires real kubeconfig
            die(f"failed to load kubeconfig: {error}")
        self.custom = client.CustomObjectsApi()
        self.apps = client.AppsV1Api()
        self.core = client.CoreV1Api()

    def _with_auth_retry[R](self, operation: Callable[[], R]) -> R:
        try:
            return operation()
        except ApiException as error:
            if error.status != 401:
                raise
            self._load_config()
            return operation()

    def list_applications(self, namespace: str | None = None) -> list[ArgoApplication]:
        if namespace is None:
            raw = self._with_auth_retry(
                lambda: self.custom.list_cluster_custom_object(GROUP, VERSION, PLURAL)
            )
        else:
            raw = self._with_auth_retry(
                lambda: self.custom.list_namespaced_custom_object(
                    GROUP,
                    VERSION,
                    namespace,
                    PLURAL,
                )
            )
        return parse_application_list(cast(JsonObject, raw))

    def _patch(self, app: ArgoApplication, body: object) -> None:
        self._with_auth_retry(
            lambda: self.custom.patch_namespaced_custom_object(
                group=GROUP,
                version=VERSION,
                namespace=app.namespace,
                plural=PLURAL,
                name=app.name,
                body=body,
            )
        )

    def annotate_refresh(self, app: ArgoApplication) -> None:
        self._patch(
            app,
            {"metadata": {"annotations": {"argocd.argoproj.io/refresh": "hard"}}},
        )

    def sync(self, app: ArgoApplication, *, force: bool = False) -> None:
        if force:
            with contextlib.suppress(ApiException):
                self._patch(app, [{"op": "remove", "path": "/operation"}])
        self.annotate_refresh(app)
        self._patch(
            app,
            {
                "operation": {
                    "initiatedBy": {
                        "username": "argosync-force" if force else "argosync"
                    },
                    "sync": {"prune": True},
                }
            },
        )

    def disable_autosync(self, app: ArgoApplication) -> None:
        now = datetime.datetime.now(datetime.UTC)
        until = (now + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        actor = os.environ.get("USER", "unknown")
        self._patch(
            app,
            {
                "spec": {"syncPolicy": {"automated": {"enabled": False}}},
                "metadata": {
                    "annotations": {
                        "ops.homelab.sphr2k.io/autosync-suspended-until": until,
                        "ops.homelab.sphr2k.io/autosync-suspended-by": actor,
                    }
                },
            },
        )

    def enable_autosync(self, app: ArgoApplication) -> None:
        self._patch(
            app,
            {
                "spec": {"syncPolicy": {"automated": {"enabled": True}}},
                "metadata": {
                    "annotations": {
                        "ops.homelab.sphr2k.io/autosync-suspended-until": None,
                        "ops.homelab.sphr2k.io/autosync-suspended-by": None,
                        "ops.homelab.sphr2k.io/autosync-suspended-reason": None,
                    }
                },
            },
        )

    def scale_reconcilers(self, replicas: int) -> None:
        body = {"spec": {"replicas": replicas}}
        self._with_auth_retry(
            lambda: self.apps.patch_namespaced_deployment(
                "argocd-applicationset-controller",
                "argocd",
                body,
            )
        )
        self._with_auth_retry(
            lambda: self.apps.patch_namespaced_stateful_set(
                "argocd-application-controller",
                "argocd",
                body,
            )
        )

    def reconciler_pod_names(self) -> dict[str, list[str]]:
        pod_list = cast(
            client.V1PodList,
            self._with_auth_retry(lambda: self.core.list_namespaced_pod("argocd")),
        )
        names = [
            pod.metadata.name
            for pod in (pod_list.items or [])
            if pod.metadata is not None and pod.metadata.name is not None
        ]
        return {
            "application-controller": [
                name
                for name in names
                if name.startswith("argocd-application-controller-")
            ],
            "applicationset-controller": [
                name
                for name in names
                if name.startswith("argocd-applicationset-controller-")
            ],
        }
