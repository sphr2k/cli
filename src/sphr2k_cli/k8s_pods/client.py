# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportGeneralTypeIssues=false, reportOptionalMemberAccess=false, reportAttributeAccessIssue=false
from __future__ import annotations

import os
import subprocess
from collections.abc import Callable

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.console import die

from .model import Pod


class K8sPodsClient:
    def __init__(self) -> None:
        self._load_config()

    def _load_config(self) -> None:
        try:
            context = os.environ.get("KUBE_CONTEXT")
            config.load_kube_config(context=context)
        except Exception as error:  # pragma: no cover
            die(f"failed to load kubeconfig: {error}")
        self.core = client.CoreV1Api()

    def _with_auth_retry[R](self, operation: Callable[[], R]) -> R:
        try:
            return operation()
        except ApiException as error:
            if error.status != 401:
                raise
            self._load_config()
            return operation()

    def list_pods(self, namespace: str | None = None) -> list[Pod]:
        if namespace:
            pod_list = self._with_auth_retry(lambda: self.core.list_namespaced_pod(namespace))
        else:
            pod_list = self._with_auth_retry(lambda: self.core.list_pod_for_all_namespaces())

        pods: list[Pod] = []
        for item in pod_list.items or []:
            meta = item.metadata
            spec = item.spec
            status = item.status
            ns = meta.namespace or "default"
            name = meta.name or ""
            phase = getattr(status, "phase", "Unknown") or "Unknown"
            node = getattr(spec, "node_name", "") or getattr(status, "host_ip", "") or ""
            containers = tuple(c.name for c in (spec.containers or []) if c.name)
            # ready/restarts
            statuses = status.container_statuses or []
            ready_count = sum(1 for cs in statuses if cs.ready)
            restarts = sum(cs.restart_count or 0 for cs in statuses)
            total = len(containers) if containers else len(statuses)
            ready = f"{ready_count}/{total}" if total else "0/0"
            # age
            from .parser import format_age

            age = format_age(meta.creation_timestamp.isoformat() if meta.creation_timestamp else "")
            pods.append(
                Pod(
                    namespace=ns,
                    name=name,
                    phase=phase,
                    ready=ready,
                    restarts=restarts,
                    age=age,
                    node=node,
                    containers=containers,
                )
            )
        return pods

    def exec_shell(self, pod: Pod, container: str | None = None) -> None:
        # interactive exec - uses kubectl as subprocess for proper TTY handling
        target_container = container or (pod.containers[0] if pod.containers else None)
        base_probe = ["kubectl", "exec", "-n", pod.namespace, pod.name]
        base_exec = ["kubectl", "exec", "-it", "-n", pod.namespace, pod.name]
        if target_container:
            base_probe += ["-c", target_container]
            base_exec += ["-c", target_container]
        # try shells in order
        for shell in ("bash", "sh"):
            # probe
            probe = subprocess.run(
                [*base_probe, "--", shell, "-c", "exit"],
                capture_output=True,
            )
            if probe.returncode == 0:
                subprocess.run([*base_exec, "--", shell])
                return
        die(f"No viable shell in {pod.key}" + (f" container {target_container}" if target_container else ""))

    def logs(self, pod: Pod, container: str | None = None) -> None:
        # simple: follow logs
        cmd = ["kubectl", "logs", "-n", pod.namespace, pod.name, "--tail=100", "-f"]
        if container:
            cmd += ["-c", container]
        subprocess.run(cmd)

    def delete_pod(self, pod: Pod) -> None:
        self._with_auth_retry(lambda: self.core.delete_namespaced_pod(pod.name, pod.namespace))
