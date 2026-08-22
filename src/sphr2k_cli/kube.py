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
        self._load_config()

    def _load_config(self) -> None:
        try:
            ctx = os.environ.get("KUBE_CONTEXT")
            config.load_kube_config(context=ctx)
        except Exception as e:  # noqa: BLE001  # pragma: no cover - needs real kubeconfig
            die(f"failed to load kubeconfig: {e}")
        self.custom = client.CustomObjectsApi()
        self.apps = client.AppsV1Api()
        self.core = client.CoreV1Api()

    def _with_auth_retry(self, func, *args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ApiException as e:
            if getattr(e, "status", None) == 401:
                # token stale (pinniped) – reload kubeconfig (re-exec) and retry once
                try:
                    self._load_config()
                except Exception:  # noqa: BLE001, S110
                    pass
                return func(*args, **kwargs)
            raise

    def list_applications(self, namespace: str | None = None) -> list[dict]:
        if namespace:
            obj = self._with_auth_retry(
                self.custom.list_namespaced_custom_object, GROUP, VERSION, namespace, PLURAL
            )
        else:
            obj = self._with_auth_retry(
                self.custom.list_cluster_custom_object, GROUP, VERSION, PLURAL
            )
        out = []
        for it in obj.get("items", []):
            meta = it["metadata"]
            spec = it.get("spec", {})
            status = it.get("status", {})
            auto = spec.get("syncPolicy", {}).get("automated")
            autosync = "off" if (auto is None or auto.get("enabled") is False) else "on"
            # operation phase for sync/force tracking (Running -> Succeeded)
            op_state = status.get("operationState", {}) or {}
            operation = op_state.get("phase")  # Running, Succeeded, Failed, Error, Terminating or None
            operation_started = op_state.get("startedAt", "")
            operation_finished = op_state.get("finishedAt", "")
            # for refresh tracking, resourceVersion changes when controller processes hard refresh
            resource_version = meta.get("resourceVersion", "")
            observed = status.get("observedAt") or status.get("reconciledAt") or ""
            # comment: render commit from history (e.g. "render: e06f96be6")
            history = status.get("history", []) or []
            comment = ""
            if history:
                rev = history[0].get("revision", "")
                if rev:
                    comment = f"render: {rev[:8]}"
            # lastSync: e.g. "Sync OK to 5ec8d33" / operation phase
            op_result_rev = ""
            if op_state.get("syncResult"):
                op_result_rev = op_state["syncResult"].get("revision", "")[:7]
            elif status.get("sync"):
                op_result_rev = status["sync"].get("revision", "")[:7]
            sync_status = status.get("sync", {}).get("status", "Unknown")
            health_status = status.get("health", {}).get("status", "Unknown")
            # split into STATUS and LAST RESULT (per user request)
            # STATUS: Running / Sync OK / OutOfSync / Failed etc.
            if operation in ("Running", "Terminating"):
                op_status = "Running"
            elif operation in ("Failed", "Error"):
                op_status = operation
            elif operation == "Succeeded":
                if sync_status == "Synced" and health_status == "Healthy":
                    op_status = "Sync OK"
                elif sync_status == "Synced":
                    op_status = "Synced"
                else:
                    op_status = sync_status
            else:  # no operation
                if sync_status == "Synced" and health_status == "Healthy":
                    op_status = "Sync OK"
                elif sync_status == "Synced":
                    op_status = "Synced"
                else:
                    op_status = sync_status
            last_result = f"to {op_result_rev}" if op_result_rev else ""
            # keep old combined for backwards compat
            last_sync = f"{op_status} {last_result}".strip()
            if last_sync.endswith(" to"):
                last_sync = last_sync[:-3].strip()
            out.append({
                "namespace": meta["namespace"],
                "name": meta["name"],
                "health": status.get("health", {}).get("status", "Unknown"),
                "sync": status.get("sync", {}).get("status", "Unknown"),
                "autosync": autosync,
                "revision": status.get("sync", {}).get("revision", "-"),
                "comment": comment,
                "lastSync": last_sync,
                "opStatus": op_status,
                "lastResult": last_result,
                "operation": operation,
                "operationStartedAt": operation_started,
                "operationFinishedAt": operation_finished,
                "resourceVersion": resource_version,
                "observedAt": observed,
            })
        return out

    def _patch(self, app: dict, body: dict) -> None:
        self._with_auth_retry(
            self.custom.patch_namespaced_custom_object,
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
