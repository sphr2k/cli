# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportGeneralTypeIssues=false, reportOptionalMemberAccess=false, reportAttributeAccessIssue=false
from __future__ import annotations

import os
import sys
import threading
from collections.abc import Callable, Iterator
from contextlib import suppress
from typing import Protocol, cast

from kubernetes import client, config
from kubernetes.client.exceptions import ApiException
from kubernetes.stream import stream

from sphr2k_cli.console import console, die

from .model import Pod
from .parser import format_age


class _LogStream(Protocol):
    def __iter__(self) -> Iterator[bytes]: ...
    def read(self) -> bytes: ...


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
                f"could not verify a shell (bash/sh) in {pod.key}"
                + (f" container {target_container}" if target_container else "")
            )
        self._exec_interactive(pod, target_container, shell)

    def _probe_shell(self, pod: Pod, container: str | None) -> str | None:
        """Probe for a usable shell (bash, then sh) in the pod.

        The probe runs a non-interactive exec with `_preload_content=True` and does
        not inspect the probed command's exit code, so a missing shell binary may not
        be perfectly detected; the interactive exec in `_exec_interactive` surfaces
        such errors at the point of use.
        """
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
            _LogStream,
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
        if follow:
            for line in resp:
                self._write_log_chunk(line)
        else:
            self._write_log_chunk(resp.read())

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
        pod_obj = cast(
            client.V1Pod,
            self._with_auth_retry(lambda: self.core.read_namespaced_pod(pod.name, pod.namespace)),
        )
        self._print_pod(pod_obj)
        events = cast(
            client.CoreV1EventList,
            self._with_auth_retry(
                lambda: self.core.list_namespaced_event(
                    pod.namespace,
                    field_selector=f"involvedObject.name={pod.name},involvedObject.kind=Pod",
                )
            ),
        )
        self._print_events(events)

    @staticmethod
    def _print_pod(pod: client.V1Pod) -> None:
        meta = pod.metadata
        spec = pod.spec
        status = pod.status
        name = meta.name or ""
        ns = meta.namespace or ""
        console.print(f"[bold]Pod:[/bold] {ns}/{name}")
        console.print(f"  Node:    {spec.node_name or '-'}")
        console.print(f"  Pod IP:  {status.pod_ip or '-'}")
        console.print(f"  Phase:   {status.phase or 'Unknown'}")
        console.print(f"  Labels:  {dict(meta.labels or {})}")
        console.print("[bold]Containers:[/bold]")
        for c in spec.containers or []:
            cname = c.name
            console.print(f"  - {cname}  image={c.image or '-'}")
            for cs in status.container_statuses or []:
                if cs.name != cname:
                    continue
                console.print(f"      ready={cs.ready} restarts={cs.restart_count or 0}")
                state = cs.state
                if state is not None:
                    console.print(f"      state={_summarize_state(state)}")
                break

    @staticmethod
    def _print_events(events: client.CoreV1EventList) -> None:
        items = events.items or []
        if not items:
            return
        console.print("[bold]Events:[/bold]")
        for ev in items:
            ts = ev.last_timestamp or ev.event_time
            stamp = ts.isoformat() if ts else ""
            etype = ev.type or ""
            reason = ev.reason or ""
            message = ev.message or ""
            console.print(f"  {stamp}  {etype}  {reason}: {message}")


def _summarize_state(state: client.V1ContainerState) -> str:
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
