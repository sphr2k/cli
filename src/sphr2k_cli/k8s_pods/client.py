# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportGeneralTypeIssues=false, reportOptionalMemberAccess=false, reportAttributeAccessIssue=false
from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable
from contextlib import suppress
from typing import Any, cast

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.stream import stream

from sphr2k_cli.console import console, die

from .model import Pod
from .parser import format_age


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
        """Open an interactive shell in the pod using the Python kubernetes client.

        Probes for a usable shell (bash, then sh) via a non-interactive exec and
        then attaches an interactive TTY session. No external CLI is invoked.
        """
        target_container = container or (pod.containers[0] if pod.containers else None)
        shell = self._probe_shell(pod, target_container)
        if shell is None:
            die(
                f"No viable shell (bash/sh) in {pod.key}"
                + (f" container {target_container}" if target_container else "")
            )
        self._exec_interactive(pod, target_container, shell)

    def _probe_shell(self, pod: Pod, container: str | None) -> str | None:
        # Only an ApiException (pod unreachable / exec rejected) means "try the next
        # shell". Any other exception (network, auth, transport) is a real failure and
        # must surface to the caller rather than being masked as "no viable shell".
        for shell in ("bash", "sh"):
            try:
                self._with_auth_retry(
                    lambda shell=shell: stream(
                        self.core.connect_get_namespaced_pod_exec,
                        pod.name,
                        pod.namespace,
                        command=[shell, "-c", "exit 0"],
                        container=container,
                        stderr=True,
                        stdin=False,
                        stdout=True,
                        tty=False,
                        _preload_content=True,
                    )
                )
                return shell
            except ApiException:
                continue
        return None

    def _exec_interactive(self, pod: Pod, container: str | None, shell: str) -> None:
        import termios
        import tty

        resp = self._with_auth_retry(
            lambda: stream(
                self.core.connect_get_namespaced_pod_exec,
                pod.name,
                pod.namespace,
                command=[shell],
                container=container,
                stderr=True,
                stdin=True,
                stdout=True,
                tty=True,
                _preload_content=False,
            )
        )

        old_term_settings = None
        if sys.stdin.isatty():
            old_term_settings = termios.tcgetattr(sys.stdin)
            tty.setraw(sys.stdin)

        # Forward local stdin into the pod shell in a background thread so the
        # main loop can concurrently drain the pod's stdout/stderr.
        def pump_stdin() -> None:
            try:
                while resp.is_open():
                    if not sys.stdin.isatty():
                        break
                    ch = sys.stdin.read(1)
                    if not ch:
                        break
                    if resp.is_open():
                        resp.write_stdin(ch)
            except EOFError, OSError, ValueError:
                pass

        pump = threading.Thread(target=pump_stdin, daemon=True)
        if sys.stdin.isatty():
            pump.start()

        try:
            while resp.is_open():
                resp.update(timeout=0.2)
                out = resp.read_stdout()
                err = resp.read_stderr()
                if out:
                    sys.stdout.write(out)
                    sys.stdout.flush()
                if err:
                    sys.stderr.write(err)
                    sys.stderr.flush()
        except KeyboardInterrupt:
            # In raw mode Ctrl-C is delivered to the shell; just stop draining.
            pass
        finally:
            if old_term_settings is not None:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, old_term_settings)
            if resp.is_open():
                with suppress(Exception):
                    resp.close()

    def logs(self, pod: Pod, container: str | None = None, *, follow: bool = True) -> None:
        """Stream or fetch pod logs via the Python kubernetes client.

        For a single pod (follow=True) the log stream is followed until
        interrupted (Ctrl-C). For multiple pods (follow=False) the last 100
        lines are fetched and printed once.
        """
        resp = cast(
            Any,
            self._with_auth_retry(
                lambda: self.core.read_namespaced_pod_log(
                    name=pod.name,
                    namespace=pod.namespace,
                    container=container,
                    tail_lines=100,
                    follow=follow,
                    _preload_content=False,
                )
            ),
        )
        try:
            if follow:
                for line in resp:
                    self._write_log_chunk(line)
            else:
                self._write_log_chunk(resp.read())
        except KeyboardInterrupt:
            pass

    @staticmethod
    def _write_log_chunk(chunk: object) -> None:
        if chunk is None:
            return
        if isinstance(chunk, bytes):
            chunk = chunk.decode("utf-8", errors="replace")
        sys.stdout.write(str(chunk))
        sys.stdout.flush()

    def delete_pod(self, pod: Pod) -> None:
        self._with_auth_retry(lambda: self.core.delete_namespaced_pod(pod.name, pod.namespace))

    def describe_pod(self, pod: Pod) -> None:
        """Print pod details and related events using the Python client."""
        obj = self._with_auth_retry(lambda: self.core.read_namespaced_pod(pod.name, pod.namespace))
        self._print_pod(obj)
        events = self._with_auth_retry(
            lambda: self.core.list_namespaced_event(
                pod.namespace,
                field_selector=f"involvedObject.name={pod.name},involvedObject.kind=Pod",
            )
        )
        self._print_events(events)

    @staticmethod
    def _print_pod(obj: object) -> None:
        meta = getattr(obj, "metadata", None)
        spec = getattr(obj, "spec", None)
        status = getattr(obj, "status", None)
        name = getattr(meta, "name", "") or ""
        ns = getattr(meta, "namespace", "") or ""
        console.print(f"[bold]Pod:[/bold] {ns}/{name}")
        console.print(f"  Node:    {getattr(spec, 'node_name', '') or '-'}")
        console.print(f"  Pod IP:  {getattr(status, 'pod_ip', '') or '-'}")
        console.print(f"  Phase:   {getattr(status, 'phase', 'Unknown')}")
        console.print(f"  Labels:  {dict(getattr(meta, 'labels', None) or {})}")
        console.print("[bold]Containers:[/bold]")
        for c in getattr(spec, "containers", None) or []:
            cname = getattr(c, "name", "?")
            console.print(f"  - {cname}  image={getattr(c, 'image', '-')}")
            for cs in getattr(status, "container_statuses", None) or []:
                if getattr(cs, "name", None) != cname:
                    continue
                console.print(
                    f"      ready={getattr(cs, 'ready', False)} "
                    f"restarts={getattr(cs, 'restart_count', 0)}"
                )
                state = getattr(cs, "state", None)
                if state is not None:
                    console.print(f"      state={_summarize_state(state)}")
                break

    @staticmethod
    def _print_events(events: object) -> None:
        items = getattr(events, "items", None) or []
        if not items:
            return
        console.print("[bold]Events:[/bold]")
        for ev in items:
            ts = getattr(ev, "last_timestamp", None) or getattr(ev, "event_time", None)
            stamp = ts.isoformat() if ts else ""
            etype = getattr(ev, "type", "") or ""
            reason = getattr(ev, "reason", "") or ""
            message = getattr(ev, "message", "") or ""
            console.print(f"  {stamp}  {etype}  {reason}: {message}")


def _summarize_state(state: object) -> str:
    for key in ("running", "waiting", "terminated"):
        sub = getattr(state, key, None)
        if sub is not None:
            detail = ""
            if key == "running":
                started = getattr(sub, "started_at", None)
                detail = f" since {started.isoformat()}" if started else ""
            elif key == "waiting":
                detail = f" ({getattr(sub, 'reason', '')})"
            elif key == "terminated":
                detail = f" (exit {getattr(sub, 'exit_code', '?')}, {getattr(sub, 'reason', '')})"
            return f"{key}{detail}"
    return "unknown"
