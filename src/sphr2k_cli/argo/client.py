# pyright: reportAny=false, reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
from __future__ import annotations

import datetime
import os
from collections.abc import Callable, Mapping, Sequence
from typing import cast

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.console import die

from .model import ArgoApplication

GROUP = "argoproj.io"
VERSION = "v1alpha1"
PLURAL = "applications"


type JsonObject = Mapping[str, object]


def _object(value: object) -> JsonObject:
    return cast(JsonObject, value) if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[object]:
    return cast(Sequence[object], value) if isinstance(value, (list, tuple)) else ()


def _string(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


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
        document = _object(raw)
        return [
            self._parse_application(_object(item))
            for item in _sequence(document.get("items"))
        ]

    @staticmethod
    def _parse_application(item: JsonObject) -> ArgoApplication:
        metadata = _object(item.get("metadata"))
        spec = _object(item.get("spec"))
        status = _object(item.get("status"))
        sync_policy = _object(spec.get("syncPolicy"))
        automated_value = sync_policy.get("automated")
        automated = _object(automated_value)
        autosync_enabled = bool(
            automated_value is not None and automated.get("enabled") is not False
        )

        health = _object(status.get("health"))
        sync = _object(status.get("sync"))
        operation_state = _object(status.get("operationState"))
        operation = _string(operation_state.get("phase")) or None
        sync_status = _string(sync.get("status"), "Unknown")
        health_status = _string(health.get("status"), "Unknown")

        history = _sequence(status.get("history"))
        first_history = _object(history[0]) if history else {}
        history_revision = _string(first_history.get("revision"))
        comment = f"render: {history_revision[:8]}" if history_revision else ""

        sync_result = _object(operation_state.get("syncResult"))
        result_revision = _string(sync_result.get("revision")) or _string(
            sync.get("revision")
        )
        last_result = f"to {result_revision[:7]}" if result_revision else ""

        operation_status = ArgoClient._operation_status(
            operation,
            sync_status,
            health_status,
        )

        return ArgoApplication(
            namespace=_string(metadata.get("namespace")),
            name=_string(metadata.get("name")),
            health=health_status,
            sync=sync_status,
            autosync_enabled=autosync_enabled,
            revision=_string(sync.get("revision"), "-"),
            comment=comment,
            operation_status=operation_status,
            last_result=last_result,
            operation=operation,
            operation_started_at=_string(operation_state.get("startedAt")),
            operation_finished_at=_string(operation_state.get("finishedAt")),
            resource_version=_string(metadata.get("resourceVersion")),
            observed_at=_string(status.get("observedAt"))
            or _string(status.get("reconciledAt")),
        )

    @staticmethod
    def _operation_status(operation: str | None, sync: str, health: str) -> str:
        match operation:
            case "Running" | "Terminating":
                return "Running"
            case "Failed" | "Error":
                return operation
            case "Succeeded":
                if sync == "Synced" and health == "Healthy":
                    return "Sync OK"
                return "Synced" if sync == "Synced" else sync
            case _:
                if sync == "Synced" and health == "Healthy":
                    return "Sync OK"
                return "Synced" if sync == "Synced" else sync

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
            try:
                self._patch(app, [{"op": "remove", "path": "/operation"}])
            except ApiException:
                pass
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
        pod_list = self._with_auth_retry(lambda: self.core.list_namespaced_pod("argocd"))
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
