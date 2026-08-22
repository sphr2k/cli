from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable, Hashable, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto

from .model import (
    ActionEvent,
    CompletionProbe,
    RefreshEvent,
    RefreshMode,
    RefreshReason,
    SelectionAction,
    SelectorConfig,
)


def fuzzy_match(target: str, query: str) -> bool:
    if not query:
        return True
    characters = iter(target.casefold())
    return all(character in characters for character in query.casefold())


class RuntimeUpdate(Enum):
    ACTION_STARTED = auto()
    ITEMS_REFRESHED = auto()
    PROGRESS = auto()
    COMPLETED = auto()


@dataclass(slots=True)
class SelectorState[T, K: Hashable]:
    items: tuple[T, ...] = ()
    query: str = ""
    marked: set[K] = field(default_factory=set)
    sort_column: str | None = None
    sort_reverse: bool = False
    pending: set[K] = field(default_factory=set)
    done: set[K] = field(default_factory=set)
    timed_out: set[K] = field(default_factory=set)
    busy: bool = False
    status: str = ""

    def replace_items(self, items: Sequence[T], key_of: Callable[[T], K]) -> None:
        self.items = tuple(items)
        available = {key_of(item) for item in self.items}
        self.marked.intersection_update(available)

    def toggle_mark(self, key: K) -> None:
        if key in self.marked:
            self.marked.remove(key)
        else:
            self.marked.add(key)

    def clear_activity(self) -> None:
        self.done.clear()
        self.timed_out.clear()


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

    @property
    def actions(self) -> tuple[SelectionAction[T], ...]:
        return self.config.actions

    def action(self, action_id: str) -> SelectionAction[T]:
        try:
            return self._actions[action_id]
        except KeyError as error:
            raise ValueError(f"unknown selector action: {action_id}") from error

    async def load(self, reason: RefreshReason) -> None:
        await self.config.hooks.before_refresh(
            RefreshEvent(reason=reason, items=self.state.items)
        )
        try:
            items = tuple(await self.config.source.load())
        except Exception as error:
            await self.config.hooks.on_error(error)
            raise
        self.state.replace_items(items, self.config.key)
        await self.config.hooks.after_refresh(RefreshEvent(reason=reason, items=items))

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
            sorted(
                visible,
                key=lambda item: column.render(item).casefold(),
                reverse=self.state.sort_reverse,
            )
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
        action = self.action(action_id)
        selected = tuple(items)
        if not selected:
            return

        selected_keys = {self.config.key(item) for item in selected}
        probes = self._completion_probes(action, selected)
        self.state.pending = set(selected_keys)
        self.state.done.clear()
        self.state.timed_out.clear()
        self.state.busy = True
        self.state.status = f"{action.label}: {len(selected)} item(s)"

        event = ActionEvent(action_id=action.id, items=selected)
        await self.config.hooks.before_action(event)
        try:
            await action.execute(selected)
            await self.config.hooks.after_action(event)
            yield RuntimeUpdate.ACTION_STARTED
            async for update in self._refresh_after_action(action, probes):
                yield update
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
                raise TypeError(
                    f"polling action {action.id!r} must provide a completion probe"
                )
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
                async for update in self._poll(probes):
                    yield update

        self.state.busy = False
        self.state.status = (
            "poll timed out"
            if self.state.timed_out
            else f"✓ {action.label}: complete"
        )
        yield RuntimeUpdate.COMPLETED

    async def _poll(
        self,
        probes: dict[K, CompletionProbe[T]],
    ) -> AsyncIterator[RuntimeUpdate]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self.config.polling.timeout_seconds

        while self.state.pending and loop.time() < deadline:
            await self.load(RefreshReason.POLL)
            completed = {
                key
                for key in self.state.pending
                if probes[key].complete(self.item_by_key(key))
            }
            self.state.pending.difference_update(completed)
            self.state.done.update(completed)
            yield RuntimeUpdate.PROGRESS
            if self.state.pending:
                await asyncio.sleep(self.config.polling.interval_seconds)

        if self.state.pending:
            self.state.timed_out.update(self.state.pending)
            self.state.pending.clear()
            yield RuntimeUpdate.PROGRESS
