from __future__ import annotations

import sys

import pytest
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.k8s_pods.model import Pod


def pod(namespace: str, name: str) -> Pod:
    return Pod(
        namespace=namespace,
        name=name,
        phase="Running",
        ready="1/1",
        restarts=0,
        age="5m",
        node="node-1",
        containers=("app",),
    )


class FakePodsClient:
    def __init__(
        self,
        pods: list[Pod],
        fail_keys: set[str] | None = None,
        interrupt_keys: set[str] | None = None,
    ) -> None:
        self._pods = pods
        self.fail_keys = fail_keys or set()
        self.interrupt_keys = interrupt_keys or set()
        self.delete_calls: list[str] = []
        self.logs_calls: list[str] = []
        self.logs_follow: list[bool | None] = []

    def list_pods(self, namespace: str | None = None) -> list[Pod]:
        return self._pods

    def delete_pod(self, p: Pod) -> None:
        self.delete_calls.append(p.key)
        if p.key in self.fail_keys:
            raise ApiException(status=403, reason="Forbidden")

    def logs(self, p: Pod, container: str | None = None, *, follow: bool = True) -> None:
        self.logs_calls.append(p.key)
        self.logs_follow.append(follow)
        if p.key in self.fail_keys:
            raise ApiException(status=500, reason="Internal")
        if p.key in self.interrupt_keys:
            raise KeyboardInterrupt


def _patch(monkeypatch: pytest.MonkeyPatch, fake: FakePodsClient) -> None:
    monkeypatch.setattr("sphr2k_cli.tools.kpods.PodClient", lambda: fake)  # type: ignore[arg-type]
    monkeypatch.setattr("sphr2k_cli.tools.kpods.PodSession", lambda: fake)  # type: ignore[arg-type]


def test_kpods_delete_dry_run_no_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "foo-a"), pod("default", "foo-b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    from sphr2k_cli.tools.kpods import delete

    delete(workload="foo", dry_run=True, yes=True)
    assert fake.delete_calls == []


def test_kpods_delete_multi_without_yes_non_tty_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "foo-a"), pod("default", "foo-b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    from sphr2k_cli.tools.kpods import delete

    with pytest.raises(SystemExit) as exc:
        delete(workload="foo", yes=False)
    assert exc.value.code == 1
    assert fake.delete_calls == []


def test_kpods_delete_with_yes_skips_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "foo-a"), pod("default", "foo-b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    from sphr2k_cli.tools.kpods import delete

    delete(workload="foo", yes=True)
    assert len(fake.delete_calls) == 2


def test_kpods_delete_partial_failure_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "foo-a"), pod("default", "foo-b")]
    fake = FakePodsClient(pods, fail_keys={"default/foo-b"})
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    from sphr2k_cli.tools.kpods import delete

    with pytest.raises(SystemExit) as exc:
        delete(workload="foo", yes=True)
    assert exc.value.code == 1
    assert len(fake.delete_calls) == 2


def test_kpods_delete_single_non_tty_without_yes_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "solo")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    from sphr2k_cli.tools.kpods import delete

    with pytest.raises(SystemExit) as exc:
        delete(workload="solo", yes=False)
    assert exc.value.code == 1
    assert fake.delete_calls == []


def test_kpods_delete_single_non_tty_with_yes_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "solo")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    from sphr2k_cli.tools.kpods import delete

    delete(workload="solo", yes=True)
    assert fake.delete_calls == ["default/solo"]


def test_kpods_logs_dry_run_no_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "foo-a")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    from sphr2k_cli.tools.kpods import logs

    logs(workload="foo", dry_run=True, yes=True)
    assert fake.logs_calls == []


def test_kpods_logs_multi_without_yes_non_tty_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    """L7: logs is read-only, multi-match does NOT require confirmation."""
    pods = [pod("default", "foo-a"), pod("default", "foo-b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    from sphr2k_cli.tools.kpods import logs

    # should succeed without --yes and without prompting
    logs(workload="foo", yes=False)
    assert len(fake.logs_calls) == 2
    # H2: multi-pod logs must not follow (-f)
    assert fake.logs_follow == [False, False]


def test_kpods_logs_single_uses_follow(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "solo")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    from sphr2k_cli.tools.kpods import logs

    logs(workload="solo", yes=False)
    assert fake.logs_calls == ["default/solo"]
    assert fake.logs_follow == [True]


def test_kpods_logs_failure_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "foo-a"), pod("default", "foo-b")]
    fake = FakePodsClient(pods, fail_keys={"default/foo-b"})
    _patch(monkeypatch, fake)
    from sphr2k_cli.tools.kpods import logs

    with pytest.raises(SystemExit) as exc:
        logs(workload="foo", yes=True)
    assert exc.value.code == 1
    assert len(fake.logs_calls) == 2


def test_kpods_logs_session_failure_propagates() -> None:
    """B1: the session must raise (KubeApiError) when the underlying API call fails."""
    from unittest.mock import MagicMock

    from sphr2k_cli.k8s_pods.session import PodSession
    from sphr2k_cli.kube import KubeApiError, KubeSession

    session = PodSession.__new__(PodSession)
    session.kube = KubeSession.__new__(KubeSession)
    session.kube._core = MagicMock()
    session.kube._core.read_namespaced_pod_log.side_effect = ApiException(
        status=500, reason="Internal"
    )

    p = pod("default", "fail-pod")
    with pytest.raises(KubeApiError):
        session.logs(p, follow=True)


def test_kpods_logs_interrupt_during_follow_exits_130(monkeypatch: pytest.MonkeyPatch) -> None:
    """A Ctrl-C during follow is reported as interrupted, not success, and exits 130."""
    pods = [pod("default", "solo")]
    fake = FakePodsClient(pods, interrupt_keys={"default/solo"})
    _patch(monkeypatch, fake)
    from sphr2k_cli.tools.kpods import logs

    with pytest.raises(SystemExit) as exc:
        logs(workload="solo", yes=False)
    assert exc.value.code == 130
    assert len(fake.logs_calls) == 1
    assert fake.logs_follow == [True]


def test_kpods_empty_workload_non_tty_without_yes_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "a"), pod("default", "b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    from sphr2k_cli.tools.kpods import delete

    with pytest.raises(SystemExit) as exc:
        delete(workload="", yes=False)
    assert exc.value.code == 1


def test_kpods_empty_workload_tty_invokes_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: omitted workload in a TTY must select interactively, not act on all pods."""
    pods = [pod("default", "a"), pod("default", "b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    calls: list[tuple[tuple[Pod, ...], dict[str, object]]] = []

    def fake_select_many(items: object, **kwargs: object) -> tuple[Pod, ...]:
        calls.append((tuple(items), dict(kwargs)))  # type: ignore[arg-type]
        return (items[0],)  # user selects only the first pod

    monkeypatch.setattr("sphr2k_cli.fuzzy_selector.select_many", fake_select_many)
    from sphr2k_cli.tools.kpods import delete

    delete(workload="", yes=False)

    assert len(calls) == 1
    assert [p.key for p in calls[0][0]] == ["default/a", "default/b"]
    assert fake.delete_calls == ["default/a"]


def test_kpods_delete_omitted_workload_requires_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: omitted workload must never delete-all without an explicit selection or --yes."""
    pods = [pod("default", "a"), pod("default", "b"), pod("default", "c")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    def fake_select_many(items: object, **kwargs: object) -> tuple[Pod, ...]:
        return ()  # user selects nothing

    monkeypatch.setattr("sphr2k_cli.fuzzy_selector.select_many", fake_select_many)
    from sphr2k_cli.tools.kpods import delete

    with pytest.raises(SystemExit) as exc:
        delete(workload="", yes=False)
    assert exc.value.code == 1
    assert fake.delete_calls == []


def test_kpods_supplied_workload_bypasses_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    """A supplied workload returns matches directly; the selector must not be invoked."""
    pods = [pod("default", "foo-a"), pod("default", "foo-b"), pod("default", "bar")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)

    def fail_select_many(*args: object, **kwargs: object) -> tuple[Pod, ...]:
        raise AssertionError("selector must not be invoked when a workload is supplied")

    monkeypatch.setattr("sphr2k_cli.fuzzy_selector.select_many", fail_select_many)
    from sphr2k_cli.tools.kpods import delete

    delete(workload="foo", yes=True)
    assert sorted(fake.delete_calls) == ["default/foo-a", "default/foo-b"]


def test_kpods_logs_empty_workload_tty_invokes_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    """logs with an omitted workload also selects interactively in a TTY."""
    pods = [pod("default", "a"), pod("default", "b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)

    def fake_select_many(items: object, **kwargs: object) -> tuple[Pod, ...]:
        return (items[1],)

    monkeypatch.setattr("sphr2k_cli.fuzzy_selector.select_many", fake_select_many)
    from sphr2k_cli.tools.kpods import logs

    logs(workload="", yes=False)
    assert fake.logs_calls == ["default/b"]
    assert fake.logs_follow == [True]


def test_kpods_empty_workload_with_yes_acts_on_all(monkeypatch: pytest.MonkeyPatch) -> None:
    pods = [pod("default", "a"), pod("default", "b")]
    fake = FakePodsClient(pods)
    _patch(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    # need to handle confirmation for delete >1 even with yes? delete checks len>1 and yes=True -> skip
    from sphr2k_cli.tools.kpods import delete

    delete(workload="", yes=True)
    assert len(fake.delete_calls) == 2


def test_probe_shell_falls_back_to_sh() -> None:
    """_probe_shell tries bash then sh; an API error on bash falls back to sh."""
    from unittest.mock import MagicMock, patch

    from sphr2k_cli.k8s_pods.session import PodSession
    from sphr2k_cli.kube import KubeSession

    session = PodSession.__new__(PodSession)
    session.kube = KubeSession.__new__(KubeSession)
    session.kube._core = MagicMock()

    calls: list[str] = []

    def fake_stream(api_method: object, name: str, namespace: str, **kwargs: object) -> object:
        shell = str(kwargs["command"][0])  # type: ignore[index]
        calls.append(shell)
        if shell == "bash":
            raise ApiException(status=400, reason="No such command")
        return "ok"

    with patch("sphr2k_cli.kube.stream", side_effect=fake_stream):
        result = session._probe_shell(pod("default", "p"), None)

    assert result == "sh"
    assert calls == ["bash", "sh"]


def test_probe_shell_real_error_surfaces() -> None:
    """H1: a non-API error (network/transport) must surface, not be masked as 'no shell'."""
    from unittest.mock import MagicMock, patch

    from sphr2k_cli.k8s_pods.session import PodSession
    from sphr2k_cli.kube import KubeSession

    session = PodSession.__new__(PodSession)
    session.kube = KubeSession.__new__(KubeSession)
    session.kube._core = MagicMock()

    def fake_stream(api_method: object, name: str, namespace: str, **kwargs: object) -> object:
        raise ConnectionError("network down")

    with (
        patch("sphr2k_cli.kube.stream", side_effect=fake_stream),
        pytest.raises(ConnectionError),
    ):
        session._probe_shell(pod("default", "p"), None)


def test_exec_shell_raises_when_no_viable_shell() -> None:
    """No bash/sh -> explicit NoViableShellError, not a process exit."""
    from unittest.mock import MagicMock

    from sphr2k_cli.k8s_pods.model import NoViableShellError
    from sphr2k_cli.k8s_pods.session import PodSession
    from sphr2k_cli.kube import KubeApiError

    session = PodSession.__new__(PodSession)
    session.kube = MagicMock()
    session.kube.exec_stream.side_effect = KubeApiError(400, "No such command", None)

    with pytest.raises(NoViableShellError, match="could not verify a shell"):
        session.exec_shell(pod("default", "p"), None)


def test_exec_shell_uses_verified_shell_for_interactive_exec() -> None:
    """Probe uses a non-TTY exec; the interactive exec uses TTY + stdin."""
    from unittest.mock import MagicMock

    from sphr2k_cli.k8s_pods.session import PodSession

    class FakeStream:
        def is_open(self) -> bool:
            return False

    session = PodSession.__new__(PodSession)
    kube = MagicMock()
    kube.exec_stream.return_value = FakeStream()
    session.kube = kube

    session.exec_shell(pod("default", "p"), "app")

    calls = [c.kwargs for c in kube.exec_stream.call_args_list]
    assert calls[0]["command"] == ["bash", "-c", "exit 0"]
    assert calls[0]["tty"] is False
    assert calls[0]["stdin"] is False
    assert calls[0]["container"] == "app"
    assert calls[1]["command"] == ["bash"]
    assert calls[1]["tty"] is True
    assert calls[1]["stdin"] is True
    assert calls[1]["container"] == "app"


def test_describe_returns_typed_details() -> None:
    """describe reads pod + events via the Python client and returns typed data."""
    from sphr2k_cli.k8s_pods.client import PodClient

    class FakeKube:
        def __init__(self) -> None:
            self.read_calls: list[tuple[str, str]] = []
            self.event_calls: list[tuple[str, str]] = []

        def read_pod(self, name: str, namespace: str) -> dict[str, object]:
            self.read_calls.append((name, namespace))
            return {
                "metadata": {"name": "p", "namespace": "default", "labels": {"app": "x"}},
                "spec": {"nodeName": "node-1", "containers": [{"name": "app", "image": "img:1"}]},
                "status": {
                    "podIP": "10.0.0.1",
                    "phase": "Running",
                    "containerStatuses": [
                        {
                            "name": "app",
                            "ready": True,
                            "restartCount": 2,
                            "state": {"running": {"startedAt": "2026-08-22T10:00:00Z"}},
                        }
                    ],
                },
            }

        def list_pod_events(self, namespace: str, pod_name: str) -> list[dict[str, object]]:
            self.event_calls.append((namespace, pod_name))
            return [
                {
                    "lastTimestamp": "2026-08-22T10:00:00Z",
                    "type": "Normal",
                    "reason": "Pulled",
                    "message": "pulled image",
                }
            ]

    fake = FakeKube()
    client = PodClient.__new__(PodClient)
    client.kube = fake  # type: ignore[assignment]

    details = client.describe(pod("default", "p"))

    assert fake.read_calls == [("p", "default")]
    assert fake.event_calls == [("default", "p")]
    assert details.name == "p"
    assert details.node == "node-1"
    assert details.pod_ip == "10.0.0.1"
    assert details.labels == {"app": "x"}
    assert details.containers[0].ready is True
    assert details.containers[0].restarts == 2
    assert details.containers[0].state == "running since 2026-08-22T10:00:00Z"
    assert details.events[0].reason == "Pulled"
