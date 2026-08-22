from __future__ import annotations

import os

from sphr2k_cli.fuzzy_selector import Column, FuzzySelectorApp, PollingConfig, SelectorConfig

from .actions import ForceSyncAction, RefreshAction, SyncAction, ToggleAutosyncAction
from .client import ArgoClient
from .model import ArgoApplication
from .source import ArgoSource


def _health_style(item: ArgoApplication) -> str | None:
    return {
        "Healthy": "green",
        "Progressing": "yellow",
        "Degraded": "red",
        "Missing": "red",
        "Unknown": "red",
    }.get(item.health)


def _sync_style(item: ArgoApplication) -> str | None:
    return {"Synced": "green", "OutOfSync": "yellow"}.get(item.sync)


def _autosync_style(item: ArgoApplication) -> str | None:
    return "green" if item.autosync_enabled else "dim"


def _operation_style(item: ArgoApplication) -> str | None:
    return {
        "Running": "yellow",
        "Sync OK": "green",
        "Synced": "green",
        "Failed": "red",
        "Error": "red",
    }.get(item.operation_status, "dim" if item.operation_status == "OutOfSync" else None)


def create_argo_selector(client: ArgoClient) -> SelectorConfig[ArgoApplication, str]:
    return SelectorConfig(
        title="argo",
        subtitle=os.environ.get("KUBE_CONTEXT", "default"),
        source=ArgoSource(client),
        key=lambda item: item.key,
        search_text=lambda item: item.search_text,
        copy_text=lambda item: item.name,
        columns=(
            Column(key="namespace", title="NAMESPACE", render=lambda item: item.namespace),
            Column(key="name", title="NAME", render=lambda item: item.name),
            Column(
                key="health",
                title="HEALTH",
                render=lambda item: item.health,
                style=_health_style,
            ),
            Column(
                key="sync",
                title="SYNC",
                render=lambda item: item.sync,
                style=_sync_style,
            ),
            Column(
                key="autosync",
                title="AUTOSYNC",
                render=lambda item: item.autosync,
                style=_autosync_style,
            ),
            Column(
                key="comment",
                title="COMMENT",
                render=lambda item: item.comment,
                style=lambda _item: "dim",
            ),
            Column(
                key="status",
                title="STATUS",
                render=lambda item: item.operation_status,
                style=_operation_style,
            ),
            Column(
                key="last-result",
                title="LAST RESULT",
                render=lambda item: item.last_result,
                style=lambda _item: "dim",
            ),
        ),
        actions=(
            SyncAction(client),
            ForceSyncAction(client),
            ToggleAutosyncAction(client),
            RefreshAction(client),
        ),
        polling=PollingConfig(interval_seconds=1.0, timeout_seconds=30.0),
    )


def run_argo_tui(client: ArgoClient) -> None:
    FuzzySelectorApp(create_argo_selector(client)).run()
