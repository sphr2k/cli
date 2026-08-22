import datetime
import os

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from .console import die

GROUP = "argoproj.io"
VERSION = "v1alpha1"
PLURAL = "applications"


class K8s:
    def __init__(self) -> None:
        try:
            ctx = os.environ.get("KUBE_CONTEXT")
            config.load_kube_config(context=ctx)
        except Exception as e:  # noqa: BLE001  # pragma: no cover - needs real kubeconfig
            die(f"failed to load kubeconfig: {e}")
        self.custom = client.CustomObjectsApi()
        self.apps = client.AppsV1Api()
        self.core = client.CoreV1Api()

    def list_applications(self, namespace: str | None = None) -> list[dict]:
        if namespace:
            obj = self.custom.list_namespaced_custom_object(GROUP, VERSION, namespace, PLURAL)
        else:
            obj = self.custom.list_cluster_custom_object(GROUP, VERSION, PLURAL)
        out = []
        for it in obj.get("items", []):
            meta = it["metadata"]
            spec = it.get("spec", {})
            status = it.get("status", {})
            auto = spec.get("syncPolicy", {}).get("automated")
            autosync = "off" if (auto is None or auto.get("enabled") is False) else "on"
            out.append({
                "namespace": meta["namespace"],
                "name": meta["name"],
                "health": status.get("health", {}).get("status", "Unknown"),
                "sync": status.get("sync", {}).get("status", "Unknown"),
                "autosync": autosync,
                "revision": status.get("sync", {}).get("revision", "-"),
            })
        return out

    def _patch(self, app: dict, body: dict) -> None:
        self.custom.patch_namespaced_custom_object(
            group=GROUP,
            version=VERSION,
            namespace=app["namespace"],
            plural=PLURAL,
            name=app["name"],
            body=body,
        )

    def annotate_refresh(self, app: dict) -> None:
        self._patch(app, {"metadata": {"annotations": {"argocd.argoproj.io/refresh": "hard"}}})

    def sync(self, app: dict, force: bool = False) -> None:
        if force:
            try:
                self.custom.patch_namespaced_custom_object(
                    group=GROUP,
                    version=VERSION,
                    namespace=app["namespace"],
                    plural=PLURAL,
                    name=app["name"],
                    body=[{"op": "remove", "path": "/operation"}],
                )
            except ApiException:
                pass
        self.annotate_refresh(app)
        self._patch(app, {
            "operation": {
                "initiatedBy": {"username": "argosync-force" if force else "argosync"},
                "sync": {"prune": True},
            }
        })

    def disable_autosync(self, app: dict) -> None:
        now = datetime.datetime.now(datetime.UTC)
        until = (now + datetime.timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        actor = os.environ.get("USER", "unknown")
        self._patch(app, {
            "spec": {"syncPolicy": {"automated": {"enabled": False}}},
            "metadata": {"annotations": {
                "ops.homelab.sphr2k.io/autosync-suspended-until": until,
                "ops.homelab.sphr2k.io/autosync-suspended-by": actor,
            }},
        })

    def enable_autosync(self, app: dict) -> None:
        self._patch(app, {
            "spec": {"syncPolicy": {"automated": {"enabled": True}}},
            "metadata": {"annotations": {
                "ops.homelab.sphr2k.io/autosync-suspended-until": None,
                "ops.homelab.sphr2k.io/autosync-suspended-by": None,
                "ops.homelab.sphr2k.io/autosync-suspended-reason": None,
            }},
        })

    def scale_reconcilers(self, replicas: int) -> None:
        body = {"spec": {"replicas": replicas}}
        self.apps.patch_namespaced_deployment("argocd-applicationset-controller", "argocd", body)
        self.apps.patch_namespaced_stateful_set("argocd-application-controller", "argocd", body)

    def reconciler_status(self):
        dep = self.apps.read_namespaced_deployment("argocd-applicationset-controller", "argocd")
        sts = self.apps.read_namespaced_stateful_set("argocd-application-controller", "argocd")
        return dep, sts

    def reconciler_pod_names(self) -> dict[str, list[str]]:
        pods = self.core.list_namespaced_pod("argocd")
        names = [p["metadata"]["name"] for p in pods.get("items", [])]
        return {
            "application-controller": [
                n for n in names if n.startswith("argocd-application-controller-")
            ],
            "applicationset-controller": [
                n for n in names if n.startswith("argocd-applicationset-controller-")
            ],
        }
