from __future__ import annotations

import sys
import threading
from contextlib import suppress

from sphr2k_cli.kube import KubeApiError, KubeSession

from .model import NoViableShellError, Pod


class PodSession:
    """Interactive pod operations: shell exec, log streaming, shell probing.

    Raises :class:`~sphr2k_cli.kube.KubeConfigError` on construction if the
    kubeconfig cannot be loaded, :class:`NoViableShellError` when no shell
    can be verified, and :class:`~sphr2k_cli.kube.KubeApiError` on API
    failures. Never terminates the process.
    """

    def __init__(self) -> None:
        self.kube = KubeSession()

    def exec_shell(self, pod: Pod, container: str | None = None) -> None:
        """Open an interactive shell in the pod.

        Probes for a usable shell (bash, then sh) via a non-interactive exec
        and then attaches an interactive TTY session.
        """
        target_container = container or (pod.containers[0] if pod.containers else None)
        shell = self._probe_shell(pod, target_container)
        if shell is None:
            raise NoViableShellError(
                f"could not verify a shell (bash/sh) in {pod.key}"
                + (f" container {target_container}" if target_container else "")
            )
        self._exec_interactive(pod, target_container, shell)

    def _probe_shell(self, pod: Pod, container: str | None) -> str | None:
        """Probe for a usable shell (bash, then sh) in the pod.

        The probe runs a non-interactive exec and does not inspect the
        probed command's exit code, so a missing shell binary may not be
        perfectly detected; the interactive exec surfaces such errors at the
        point of use.

        Only an API rejection (KubeApiError) means "try the next shell". Any
        other exception (network, transport) is a real failure and must
        surface to the caller rather than being masked as "no viable shell".
        """
        for shell in ("bash", "sh"):
            try:
                self.kube.exec_stream(
                    pod.name,
                    pod.namespace,
                    command=[shell, "-c", "exit 0"],
                    container=container,
                    tty=False,
                    stdin=False,
                )
                return shell
            except KubeApiError:
                continue
        return None

    def _exec_interactive(self, pod: Pod, container: str | None, shell: str) -> None:
        import termios
        import tty

        resp = self.kube.exec_stream(
            pod.name,
            pod.namespace,
            command=[shell],
            container=container,
            tty=True,
            stdin=True,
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
        """Stream or fetch pod logs.

        For a single pod (follow=True) the log stream is followed until
        interrupted (Ctrl-C). For multiple pods (follow=False) the last 100
        lines are fetched and printed once.
        """
        resp = self.kube.read_pod_log(
            pod.name, pod.namespace, container, tail_lines=100, follow=follow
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
