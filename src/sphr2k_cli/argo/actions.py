from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from sphr2k_cli.fuzzy_selector import (
    CompletionProbe,
    ProbeResult,
    ProbeState,
    RefreshMode,
    SelectionAction,
)

from .client import ArgoClient
from .model import ArgoApplication


@dataclass(slots=True)
class SyncCompletionProbe:
    """Conforms to the ``CompletionProbe`` Protocol structurally (PEP 544); no base class."""

    initial_started_at: str
    seen_new_operation: bool = False

    def probe(self, current: ArgoApplication | None) -> ProbeResult:
        if current is None:
            return ProbeResult(ProbeState.SUCCEEDED, "application disappeared")

        if current.operation in {"Running", "Terminating"}:
            if (
                not self.initial_started_at
                or current.operation_started_at != self.initial_started_at
            ):
                self.seen_new_operation = True
            return ProbeResult(ProbeState.PENDING)

        if not self.initial_started_at and not current.operation_started_at:
            if current.settled:
                return ProbeResult(ProbeState.SUCCEEDED)
            return ProbeResult(ProbeState.PENDING)

        if not self.seen_new_operation:
            if (
                current.operation_started_at
                and current.operation_started_at != self.initial_started_at
            ):
                self.seen_new_operation = True
            else:
                return ProbeResult(ProbeState.PENDING)

        if current.settled:
            return ProbeResult(ProbeState.SUCCEEDED)
        if current.operation in {"Failed", "Error"}:
            return ProbeResult(ProbeState.FAILED, f"operation {current.operation}")
        return ProbeResult(ProbeState.PENDING)


@dataclass(frozen=True, slots=True)
class RefreshCompletionProbe:
    """Conforms to the ``CompletionProbe`` Protocol structurally (PEP 544); no base class."""

    initial_resource_version: str

    def probe(self, current: ArgoApplication | None) -> ProbeResult:
        if current is None:
            return ProbeResult(ProbeState.SUCCEEDED, "application disappeared")
        if (
            self.initial_resource_version
            and current.resource_version
            and current.resource_version != self.initial_resource_version
        ):
            return ProbeResult(ProbeState.SUCCEEDED)
        if current.sync == "Synced":
            return ProbeResult(ProbeState.SUCCEEDED)
        return ProbeResult(ProbeState.PENDING)


class ArgoAction(SelectionAction[ArgoApplication]):
    def __init__(self, client: ArgoClient) -> None:
        self.client = client

    async def _for_each(
        self,
        items: Sequence[ArgoApplication],
        operation: Callable[[ArgoApplication], None],
    ) -> None:
        await asyncio.gather(*(asyncio.to_thread(operation, item) for item in items))


class SyncAction(ArgoAction):
    id = "sync"
    key = "enter"
    label = "Sync"
    refresh_mode = RefreshMode.POLL

    def confirmation(self, items: Sequence[ArgoApplication]) -> str | None:
        if len(items) > 1:
            return f"Sync {len(items)} applications?"
        return None

    async def execute(self, items: Sequence[ArgoApplication]) -> None:
        await self._for_each(items, self.client.sync)

    def completion_probe(
        self,
        item: ArgoApplication,
    ) -> CompletionProbe[ArgoApplication]:
        return SyncCompletionProbe(item.operation_started_at)


class ForceSyncAction(ArgoAction):
    id = "force-sync"
    key = "ctrl+f"
    label = "Force sync"
    refresh_mode = RefreshMode.POLL

    # Per spec: force sync MUST NOT override confirmation(). The base
    # SelectionAction.confirmation() returns None, so force sync executes
    # immediately without a confirmation screen. The operator's explicit
    # choice to force sync (Ctrl-F / --force) is itself the confirmation.

    async def execute(self, items: Sequence[ArgoApplication]) -> None:
        def force_sync(item: ArgoApplication) -> None:
            self.client.sync(item, force=True)

        await self._for_each(items, force_sync)

    def completion_probe(
        self,
        item: ArgoApplication,
    ) -> CompletionProbe[ArgoApplication]:
        return SyncCompletionProbe(item.operation_started_at)


class ToggleAutosyncAction(ArgoAction):
    id = "toggle-autosync"
    key = "ctrl+a"
    label = "Toggle autosync"
    refresh_mode = RefreshMode.ONCE

    async def execute(self, items: Sequence[ArgoApplication]) -> None:
        async def toggle(item: ArgoApplication) -> None:
            operation = (
                self.client.disable_autosync
                if item.autosync_enabled
                else self.client.enable_autosync
            )
            await asyncio.to_thread(operation, item)

        await asyncio.gather(*(toggle(item) for item in items))


class RefreshAction(ArgoAction):
    id = "refresh"
    key = "ctrl+r"
    label = "Refresh"
    refresh_mode = RefreshMode.POLL

    async def execute(self, items: Sequence[ArgoApplication]) -> None:
        await self._for_each(items, self.client.annotate_refresh)

    def completion_probe(
        self,
        item: ArgoApplication,
    ) -> CompletionProbe[ArgoApplication]:
        return RefreshCompletionProbe(item.resource_version)
