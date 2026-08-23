from __future__ import annotations

import contextlib
import datetime
import os
from collections.abc import Mapping
from typing import cast

from sphr2k_cli.kube import KubeApiError, KubeSession

from .model import ArgoApplication
from .parser import parse_application_list

GROUP = "argoproj.io"
VERSION = "v1alpha1"
PLURAL = "applications"


class ArgoClient:
    def __init__(self) -> None:
        self.session = KubeSession()

    def list_applications(self, namespace: str | None = None) -> list[ArgoApplication]:
        if namespace is None:
            raw = self.session.list_cluster_custom_object(GROUP, VERSION, PLURAL)
        else:
            raw = self.session.list_namespaced_custom_object(GROUP, VERSION, namespace, PLURAL)
        return parse_application_list(raw)

    def _patch(self, app: ArgoApplication, body: object) -> None:
        self.session.patch_namespaced_custom_object(
            group=GROUP,
            version=VERSION,
            namespace=app.namespace,
            plural=PLURAL,
            name=app.name,
            body=body,
        )

    def annotate_refresh(self, app: ArgoApplication) -> None:
        self._patch(
            app,
            {"metadata": {"annotations": {"argocd.argoproj.io/refresh": "hard"}}},
        )

    def sync(self, app: ArgoApplication, *, force: bool = False) -> None:
        if force:
            with contextlib.suppress(KubeApiError):
                self._patch(app, [{"op": "remove", "path": "/operation"}])
        self.annotate_refresh(app)
        self._patch(
            app,
            {
                "operation": {
                    "initiatedBy": {"username": "argosync-force" if force else "argosync"},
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
        self.session.patch_namespaced_deployment("argocd-applicationset-controller", "argocd", body)
        self.session.patch_namespaced_stateful_set("argocd-application-controller", "argocd", body)

    def reconciler_pod_names(self) -> dict[str, list[str]]:
        names: list[str] = []
        for item in self.session.list_pods("argocd"):
            metadata = item.get("metadata")
            if isinstance(metadata, Mapping):
                # The adapter normalizes to the API shape; narrow the type params.
                meta = cast("Mapping[str, object]", metadata)
                name = meta.get("name")
                if isinstance(name, str) and name:
                    names.append(name)
        return {
            "application-controller": [
                name for name in names if name.startswith("argocd-application-controller-")
            ],
            "applicationset-controller": [
                name for name in names if name.startswith("argocd-applicationset-controller-")
            ],
        }
