from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Hashable, Sequence
from enum import Enum, auto

from .matching import fuzzy_match
from .model import (
    ActionEvent,
    Column,
    CompletionProbe,
    PollEvent,
    ProbeState,
    RefreshEvent,
    RefreshMode,
    RefreshReason,
    SelectionAction,
    SelectorConfig,
    Sortable,
)
from .state import SelectorState


class RuntimeUpdate(Enum):
    ACTION_STARTED = auto()
    ITEMS_REFRESHED = auto()
    PROGRESS = auto()
    COMPLETED = auto()


class StaticSource[T]:
    def __init__(self, items: Sequence[T]) -> None:
        self._items = tuple(items)

    async def load(self) -> Sequence[T]:
        return self._items


class SelectorRuntime[T, K: Hashable]:
    def __init__(self, config: SelectorConfig[T, K]) -> None:
        self.config = config
        self.state = SelectorState[T, K]()
        self._actions = {action.id: action for action in config.actions}
        self._columns = {column.key: column for column in config.columns}
        self._load_lock = asyncio.Lock()
        self._action_lock = asyncio.Lock()

    @property
    def actions(self) -> tuple[SelectionAction[T], ...]:
        return self.config.actions

    def action(self, action_id: str) -> SelectionAction[T]:
        try:
            return self._actions[action_id]
        except KeyError as error:
            raise ValueError(f"unknown selector action: {action_id}") from error

    async def load(self, reason: RefreshReason) -> None:
        hooks = self.config.hooks
        async with self._load_lock:
            try:
                await hooks.before_refresh(RefreshEvent(reason=reason, items=self.state.items))
                items = tuple(await self.config.source.load())
                self.state.replace_items(items, self.config.key)
                await hooks.after_refresh(RefreshEvent(reason=reason, items=items))
            except Exception as error:
                await hooks.on_error(error)
                raise

    def _column_sort_key(self, column: Column[T]) -> Callable[[T], Sortable]:
        """The sort projection for a column: explicit sort_key or rendered text."""
        if column.sort_key is not None:
            return column.sort_key
        # Default: case-insensitive rendered text (pre-sort_key behavior).
        return lambda item: column.render(item).casefold()

    def visible_items(self) -> tuple[T, ...]:
        visible = tuple(
            item
            for item in self.state.items
            if fuzzy_match(self.config.search_text(item), self.state.query)
        )
        sort_key = self.state.sort_column
        if sort_key is None:
            return visible
        column = self._columns[sort_key]
        return tuple(
            sorted(visible, key=self._column_sort_key(column), reverse=self.state.sort_reverse)
        )

    def toggle_sort(self, column_key: str) -> None:
        column = self._columns.get(column_key)
        if column is None or not column.sortable:
            return
        if self.state.sort_column == column_key:
            self.state.sort_reverse = not self.state.sort_reverse
            return
        self.state.sort_column = column_key
        self.state.sort_reverse = False

    def item_by_key(self, key: K) -> T | None:
        return next(
            (item for item in self.state.items if self.config.key(item) == key),
            None,
        )

    def selected_items(self, cursor_key: K | None) -> tuple[T, ...]:
        if self.state.marked:
            selected_keys = set(self.state.marked)
        elif cursor_key is not None:
            selected_keys = {cursor_key}
        else:
            return ()

        by_key = {self.config.key(item): item for item in self.state.items}
        return tuple(by_key[key] for key in selected_keys if key in by_key)

    async def run_action(
        self,
        action_id: str,
        items: Sequence[T],
    ) -> AsyncIterator[RuntimeUpdate]:
        if self._action_lock.locked():
            raise RuntimeError("selector action already in progress")
        async with self._action_lock:
            async for update in self._run_action_locked(action_id, items):
                yield update

    async def _run_action_locked(
        self,
        action_id: str,
        items: Sequence[T],
    ) -> AsyncIterator[RuntimeUpdate]:
        action = self.action(action_id)
        selected = tuple(items)
        if not selected:
            return

        self.state.pending = {self.config.key(item) for item in selected}
        self.state.done.clear()
        self.state.failed.clear()
        self.state.timed_out.clear()
        self.state.busy = True
        self.state.status = f"{action.label}: {len(selected)} item(s)"
        event = ActionEvent(action_id=action.id, items=selected)

        try:
            probes = self._completion_probes(action, selected)
            await self.config.hooks.before_action(event)
            await action.execute(selected)
            await self.config.hooks.after_action(event)
            yield RuntimeUpdate.ACTION_STARTED
            async for update in self._refresh_after_action(action, probes):
                yield update
        except asyncio.CancelledError:
            self.state.pending.clear()
            self.state.busy = False
            self.state.status = f"{action.label} cancelled"
            raise
        except Exception as error:
            await self.config.hooks.on_error(error)
            self.state.pending.clear()
            self.state.busy = False
            self.state.status = f"{action.label} failed: {error}"
            raise
        finally:
            self.state.marked.clear()

    def _completion_probes(
        self,
        action: SelectionAction[T],
        items: Sequence[T],
    ) -> dict[K, CompletionProbe[T]]:
        if action.refresh_mode is not RefreshMode.POLL:
            return {}

        probes: dict[K, CompletionProbe[T]] = {}
        for item in items:
            probe = action.completion_probe(item)
            if probe is None:
                raise TypeError(f"polling action {action.id!r} must provide a completion probe")
            probes[self.config.key(item)] = probe
        return probes

    async def _refresh_after_action(
        self,
        action: SelectionAction[T],
        probes: dict[K, CompletionProbe[T]],
    ) -> AsyncIterator[RuntimeUpdate]:
        match action.refresh_mode:
            case RefreshMode.NONE:
                self.state.done.update(self.state.pending)
                self.state.pending.clear()
            case RefreshMode.ONCE:
                await self.load(RefreshReason.ACTION)
                self.state.done.update(self.state.pending)
                self.state.pending.clear()
                yield RuntimeUpdate.ITEMS_REFRESHED
            case RefreshMode.POLL:
                async for update in self._poll(action.id, probes):
                    yield update

        self.state.busy = False
        self.state.status = self._activity_status(action.label)
        yield RuntimeUpdate.COMPLETED

    def _activity_status(self, label: str) -> str:
        """Summarize terminal activity; never renders failure/timeout as success."""
        parts: list[str] = []
        if self.state.failed:
            parts.append(f"{len(self.state.failed)} failed")
        if self.state.timed_out:
            parts.append(f"{len(self.state.timed_out)} timed out")
        if parts:
            return f"{label}: {', '.join(parts)}"
        return f"✓ {label}: complete"

    async def _poll(
        self,
        action_id: str,
        probes: dict[K, CompletionProbe[T]],
    ) -> AsyncIterator[RuntimeUpdate]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.polling.timeout_seconds
        attempt = 0

        while self.state.pending and loop.time() < deadline:
            attempt += 1
            await self.load(RefreshReason.POLL)
            succeeded: set[K] = set()
            failed: set[K] = set()
            for key in tuple(self.state.pending):
                result = probes[key].probe(self.item_by_key(key))
                match result.state:
                    case ProbeState.SUCCEEDED:
                        succeeded.add(key)
                    case ProbeState.FAILED:
                        failed.add(key)
                    case ProbeState.PENDING:
                        continue
            self.state.pending.difference_update(succeeded | failed)
            self.state.done.update(succeeded)
            self.state.failed.update(failed)
            await self.config.hooks.after_poll(
                PollEvent(
                    action_id=action_id,
                    attempt=attempt,
                    pending=len(self.state.pending),
                    succeeded=len(succeeded),
                    failed=len(failed),
                )
            )
            yield RuntimeUpdate.PROGRESS
            if self.state.pending:
                await asyncio.sleep(self.config.polling.interval_seconds)

        if self.state.pending:
            self.state.timed_out.update(self.state.pending)
            self.state.pending.clear()
            event = PollEvent(
                action_id=action_id,
                attempt=attempt,
                pending=0,
                succeeded=0,
                failed=0,
                timed_out=True,
            )
            await self.config.hooks.on_poll_timeout(event)
            yield RuntimeUpdate.PROGRESS
