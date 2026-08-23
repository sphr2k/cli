from __future__ import annotations

import sys

import pytest

from sphr2k_cli.argo import ArgoApplication
from sphr2k_cli.kube import KubeApiError
from sphr2k_cli.tools.argo import match_apps


def application(namespace: str, name: str) -> ArgoApplication:
    return ArgoApplication(
        namespace=namespace,
        name=name,
        health="Healthy",
        sync="Synced",
        autosync_enabled=True,
    )


def test_match_apps_matches_namespace_and_name_case_insensitively() -> None:
    apps = (
        application("argocd", "envoy"),
        application("default", "other"),
    )
    assert match_apps(apps, "ENV") == [apps[0]]
    assert match_apps(apps, "default/") == [apps[1]]
    assert match_apps(apps, "") == list(apps)


# --- helpers for CLI tests ---


def _make_apps(*names: str) -> list[ArgoApplication]:
    return [application("argocd", n) for n in names]


class FakeArgoClient:
    def __init__(
        self,
        apps: list[ArgoApplication],
        fail_keys: set[str] | None = None,
        fail_status: int = 403,
    ) -> None:
        self._apps = apps
        self.fail_keys = fail_keys or set()
        self.fail_status = fail_status
        self.sync_calls: list[tuple[str, bool]] = []
        self.disable_calls: list[str] = []
        self.enable_calls: list[str] = []
        self.scale_calls: list[int] = []
        self._reconciler_pods = {
            "application-controller": ["pod-a"],
            "applicationset-controller": ["pod-b"],
        }

    def list_applications(self, namespace: str | None = None) -> list[ArgoApplication]:
        return self._apps

    def sync(self, app: ArgoApplication, *, force: bool = False) -> None:
        self.sync_calls.append((app.key, force))
        if app.key in self.fail_keys:
            raise KubeApiError(status=self.fail_status, reason="Forbidden", body=None)

    def disable_autosync(self, app: ArgoApplication) -> None:
        self.disable_calls.append(app.key)
        if app.key in self.fail_keys:
            raise KubeApiError(status=403, reason="Forbidden", body=None)

    def enable_autosync(self, app: ArgoApplication) -> None:
        self.enable_calls.append(app.key)
        if app.key in self.fail_keys:
            raise KubeApiError(status=500, reason="Internal", body=None)

    def scale_reconcilers(self, replicas: int) -> None:
        self.scale_calls.append(replicas)
        if replicas == 0 and "fail-scale" in self.fail_keys:
            raise KubeApiError(status=403, reason="Forbidden", body=None)

    def reconciler_pod_names(self) -> dict[str, list[str]]:
        return self._reconciler_pods


def _patch_client(monkeypatch: pytest.MonkeyPatch, fake: FakeArgoClient) -> None:
    monkeypatch.setattr("sphr2k_cli.tools.argo.ArgoClient", lambda: fake)  # type: ignore[arg-type]


def test_sync_dry_run_does_not_call_client(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a", "foo-b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    from sphr2k_cli.tools.argo import sync

    sync(workload="foo", dry_run=True, yes=True)
    assert fake.sync_calls == []


def test_sync_dry_run_shows_plan_for_all_matched(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("my-app-1", "my-app-2")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    from sphr2k_cli.tools.argo import sync

    # dry_run should succeed even without TTY and without --yes because it exits before confirmation
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    sync(workload="my-app", dry_run=True, yes=False)
    assert fake.sync_calls == []


def test_sync_multi_match_without_yes_non_tty_refuses(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a", "foo-b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    from sphr2k_cli.tools.argo import sync

    with pytest.raises(SystemExit) as exc:
        sync(workload="foo", yes=False, dry_run=False)
    assert exc.value.code == 1


def test_sync_multi_match_with_yes_skips_confirmation(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a", "foo-b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    # ensure input would fail if called
    monkeypatch.setattr(
        "builtins.input",
        lambda _: (_ for _ in ()).throw(AssertionError("input should not be called")),
    )  # type: ignore[attr-defined]

    from sphr2k_cli.tools.argo import sync

    sync(workload="foo", yes=True)
    assert len(fake.sync_calls) == 2


def test_sync_multi_match_tty_prompts_and_continues_on_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a", "foo-b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "y")

    from sphr2k_cli.tools.argo import sync

    sync(workload="foo", yes=False)
    assert len(fake.sync_calls) == 2


def test_sync_multi_match_tty_prompts_and_cancels_on_n(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a", "foo-b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "n")

    from sphr2k_cli.tools.argo import sync

    with pytest.raises(SystemExit) as exc:
        sync(workload="foo", yes=False)
    assert exc.value.code == 1
    assert fake.sync_calls == []


def test_sync_per_item_partial_failure_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a", "foo-b")
    fake = FakeArgoClient(apps, fail_keys={"argocd/foo-b"})
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    # avoid confirmation for multi - use yes
    from sphr2k_cli.tools.argo import sync

    with pytest.raises(SystemExit) as exc:
        sync(workload="foo", yes=True)
    assert exc.value.code == 1
    # first succeeded, second failed
    assert len(fake.sync_calls) == 2


def test_sync_all_fail_exits_1(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a")
    fake = FakeArgoClient(apps, fail_keys={"argocd/foo-a"})
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    from sphr2k_cli.tools.argo import sync

    with pytest.raises(SystemExit) as exc:
        sync(workload="foo", yes=True)
    assert exc.value.code == 1


def test_sync_single_success_exits_0(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    from sphr2k_cli.tools.argo import sync

    # single target should not require confirmation even without yes and non-TTY
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    sync(workload="foo", yes=False)
    assert len(fake.sync_calls) == 1


def test_disable_sync_dry_run_no_mutation(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("bar-a", "bar-b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    from sphr2k_cli.tools.argo import disable_sync

    disable_sync(workload="bar", dry_run=True, yes=True)
    assert fake.disable_calls == []


def test_enable_sync_partial_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("e-a", "e-b")
    fake = FakeArgoClient(apps, fail_keys={"argocd/e-b"})
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    from sphr2k_cli.tools.argo import enable_sync

    with pytest.raises(SystemExit) as exc:
        enable_sync(workload="e-", yes=True)
    assert exc.value.code == 1
    assert len(fake.enable_calls) == 2


def test_resolve_empty_workload_non_tty_without_yes_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("a", "b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    from sphr2k_cli.tools.argo import sync

    with pytest.raises(SystemExit) as exc:
        sync(workload="", yes=False)
    assert exc.value.code == 1
    assert fake.sync_calls == []


def test_resolve_empty_workload_with_yes_returns_all(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("a", "b")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    from sphr2k_cli.tools.argo import sync

    # workload="" with yes=True should act on all without selector and without TTY
    # but then multi-match confirmation: our sync checks workload truthiness, so empty workload with yes will not re-confirm
    # It should succeed
    sync(workload="", yes=True)
    assert len(fake.sync_calls) == 2


def test_scale_down_requires_confirmation_non_tty_without_yes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = FakeArgoClient([])
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    from sphr2k_cli.tools.argo import scale

    with pytest.raises(SystemExit) as exc:
        scale(action="down", yes=False)
    assert exc.value.code == 1
    assert fake.scale_calls == []


def test_scale_down_with_yes_succeeds(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeArgoClient([])
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: False)
    from sphr2k_cli.tools.argo import scale

    scale(action="down", yes=True)
    assert fake.scale_calls == [0]


def test_scale_down_tty_prompt_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeArgoClient([])
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "yes")
    from sphr2k_cli.tools.argo import scale

    scale(action="down", yes=False)
    assert fake.scale_calls == [0]


def test_scale_down_tty_prompt_no_cancels(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeArgoClient([])
    _patch_client(monkeypatch, fake)
    monkeypatch.setattr(sys.stdout, "isatty", lambda: True)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "n")
    from sphr2k_cli.tools.argo import scale

    with pytest.raises(SystemExit) as exc:
        scale(action="down", yes=False)
    assert exc.value.code == 1
    assert fake.scale_calls == []


def test_scale_dry_run_does_not_mutate(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeArgoClient([])
    _patch_client(monkeypatch, fake)
    from sphr2k_cli.tools.argo import scale

    scale(action="down", dry_run=True, yes=True)
    assert fake.scale_calls == []
    scale(action="up", dry_run=True, yes=True)
    assert fake.scale_calls == []


def test_scale_status_does_not_require_yes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeArgoClient([])
    _patch_client(monkeypatch, fake)
    from sphr2k_cli.tools.argo import scale

    # status should not call scale_reconcilers
    scale(action="status")
    assert fake.scale_calls == []


def test_no_match_dies(monkeypatch: pytest.MonkeyPatch) -> None:
    apps = _make_apps("foo-a")
    fake = FakeArgoClient(apps)
    _patch_client(monkeypatch, fake)
    from sphr2k_cli.tools.argo import sync

    with pytest.raises(SystemExit) as exc:
        sync(workload="nomatch", yes=True)
    assert exc.value.code == 1
