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
    monkeypatch.setattr("sphr2k_cli.tools.kpods.K8sPodsClient", lambda: fake)  # type: ignore[arg-type]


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


def test_kpods_logs_client_failure_propagates() -> None:
    """B1: client.logs must raise when the underlying API call fails."""
    from unittest.mock import MagicMock

    from sphr2k_cli.k8s_pods.client import K8sPodsClient

    # bypass __init__ config load
    client = K8sPodsClient.__new__(K8sPodsClient)
    client.core = MagicMock()
    client.core.read_namespaced_pod_log.side_effect = ApiException(status=500, reason="Internal")

    p = pod("default", "fail-pod")
    with pytest.raises(ApiException):
        client.logs(p, follow=True)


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
    """_probe_shell tries bash then sh; an ApiException on bash falls back to sh."""
    from unittest.mock import MagicMock, patch

    from sphr2k_cli.k8s_pods.client import K8sPodsClient

    client = K8sPodsClient.__new__(K8sPodsClient)
    client.core = MagicMock()

    calls: list[str] = []

    def fake_stream(api_method: object, name: str, namespace: str, **kwargs: object) -> object:
        shell = str(kwargs["command"][0])  # type: ignore[index]
        calls.append(shell)
        if shell == "bash":
            raise ApiException(status=400, reason="No such command")
        return "ok"

    with patch("sphr2k_cli.k8s_pods.client.stream", side_effect=fake_stream):
        result = client._probe_shell(pod("default", "p"), None)

    assert result == "sh"
    assert calls == ["bash", "sh"]


def test_probe_shell_real_error_surfaces() -> None:
    """H1: a non-ApiException (network/auth) must surface, not be masked as 'no shell'."""
    from unittest.mock import MagicMock, patch

    from sphr2k_cli.k8s_pods.client import K8sPodsClient

    client = K8sPodsClient.__new__(K8sPodsClient)
    client.core = MagicMock()

    def fake_stream(api_method: object, name: str, namespace: str, **kwargs: object) -> object:
        raise ConnectionError("network down")

    with (
        patch("sphr2k_cli.k8s_pods.client.stream", side_effect=fake_stream),
        pytest.raises(ConnectionError),
    ):
        client._probe_shell(pod("default", "p"), None)


def test_describe_pod_uses_python_client() -> None:
    """describe_pod reads the pod and events via the Python client (no kubectl)."""
    from unittest.mock import MagicMock

    from sphr2k_cli.k8s_pods.client import K8sPodsClient

    client = K8sPodsClient.__new__(K8sPodsClient)
    client.core = MagicMock()

    pod_obj = MagicMock()
    pod_obj.metadata.name = "p"
    pod_obj.metadata.namespace = "default"
    pod_obj.metadata.labels = {"app": "x"}
    pod_obj.spec.node_name = "node-1"
    pod_obj.status.pod_ip = "10.0.0.1"
    pod_obj.status.phase = "Running"
    pod_obj.spec.containers = []
    pod_obj.status.container_statuses = []
    client.core.read_namespaced_pod.return_value = pod_obj
    client.core.list_namespaced_event.return_value = MagicMock(items=[])

    client.describe_pod(pod("default", "p"))

    client.core.read_namespaced_pod.assert_called_once_with("p", "default")
    client.core.list_namespaced_event.assert_called_once()
