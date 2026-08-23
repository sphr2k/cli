from __future__ import annotations

from sphr2k_cli.argo.actions import (
    ForceSyncAction,
    RefreshCompletionProbe,
    SyncAction,
    SyncCompletionProbe,
    ToggleAutosyncAction,
)
from sphr2k_cli.argo.client import ArgoClient
from sphr2k_cli.argo.model import ArgoApplication
from sphr2k_cli.fuzzy_selector import ProbeState


class FakeClient(ArgoClient):
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, bool | None]] = []

    def sync(self, app: ArgoApplication, *, force: bool = False) -> None:
        self.calls.append(("sync", app.key, force))

    def disable_autosync(self, app: ArgoApplication) -> None:
        self.calls.append(("disable", app.key, None))

    def enable_autosync(self, app: ArgoApplication) -> None:
        self.calls.append(("enable", app.key, None))

    def annotate_refresh(self, app: ArgoApplication) -> None:
        self.calls.append(("refresh", app.key, None))


def app(
    name: str = "envoy",
    *,
    autosync: bool = True,
    sync: str = "OutOfSync",
    health: str = "Healthy",
    operation: str | None = None,
    started: str = "",
    resource_version: str = "1",
) -> ArgoApplication:
    return ArgoApplication(
        namespace="argocd",
        name=name,
        health=health,
        sync=sync,
        autosync_enabled=autosync,
        operation=operation,
        operation_started_at=started,
        resource_version=resource_version,
    )


async def test_sync_and_force_are_distinct_actions() -> None:
    client = FakeClient()
    item = app()

    await SyncAction(client).execute((item,))
    await ForceSyncAction(client).execute((item,))

    assert client.calls == [
        ("sync", "argocd/envoy", False),
        ("sync", "argocd/envoy", True),
    ]
    assert SyncAction(client).id != ForceSyncAction(client).id
    # Per spec: force sync MUST NOT override confirmation() -> base returns None.
    conf = ForceSyncAction(client).confirmation((item,))
    assert conf is None
    # Sync still requires confirmation only for >1 targets.
    assert SyncAction(client).confirmation((item,)) is None


def test_sync_action_confirmation_only_for_multiple() -> None:
    client = FakeClient()
    single = (app(),)
    multi = (app("a"), app("b"))
    assert SyncAction(client).confirmation(single) is None
    assert SyncAction(client).confirmation(multi) is not None


async def test_toggle_autosync_dispatches_per_item_without_kind_switch() -> None:
    client = FakeClient()
    await ToggleAutosyncAction(client).execute(
        (app("on", autosync=True), app("off", autosync=False))
    )
    assert set(client.calls) == {
        ("disable", "argocd/on", None),
        ("enable", "argocd/off", None),
    }


def test_sync_completion_probe_tracks_new_operation() -> None:
    probe = SyncCompletionProbe(initial_started_at="old")
    assert probe.probe(app(operation="Running", started="new")).state is ProbeState.PENDING
    assert (
        probe.probe(app(sync="Synced", operation="Succeeded", started="new")).state
        is ProbeState.SUCCEEDED
    )


def test_sync_completion_probe_has_status_fallback() -> None:
    probe = SyncCompletionProbe(initial_started_at="")
    assert probe.probe(app(sync="Synced", operation=None, started="")).state is ProbeState.SUCCEEDED


def test_sync_completion_probe_reports_failed_operation() -> None:
    probe = SyncCompletionProbe(initial_started_at="old")
    assert probe.probe(app(operation="Running", started="new")).state is ProbeState.PENDING
    result = probe.probe(app(sync="OutOfSync", operation="Failed", started="new"))
    assert result.state is ProbeState.FAILED
    assert "Failed" in (result.message or "")


def test_sync_completion_probe_keeps_polling_unsettled_success() -> None:
    # New operation succeeded but the app is not settled yet -> keep polling.
    probe = SyncCompletionProbe(initial_started_at="old")
    assert probe.probe(app(operation="Running", started="new")).state is ProbeState.PENDING
    assert (
        probe.probe(
            app(sync="OutOfSync", health="Progressing", operation="Succeeded", started="new")
        ).state
        is ProbeState.PENDING
    )


def test_sync_completion_probe_disappearance_is_success() -> None:
    probe = SyncCompletionProbe(initial_started_at="")
    result = probe.probe(None)
    assert result.state is ProbeState.SUCCEEDED
    assert "disappeared" in (result.message or "")


def test_refresh_completion_probe_accepts_resource_version_change() -> None:
    probe = RefreshCompletionProbe(initial_resource_version="1")
    assert probe.probe(app(sync="OutOfSync", resource_version="1")).state is ProbeState.PENDING
    assert probe.probe(app(sync="OutOfSync", resource_version="2")).state is ProbeState.SUCCEEDED


def test_refresh_completion_probe_disappearance_is_success() -> None:
    probe = RefreshCompletionProbe(initial_resource_version="1")
    assert probe.probe(None).state is ProbeState.SUCCEEDED
