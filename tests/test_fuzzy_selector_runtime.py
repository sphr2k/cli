from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from sphr2k_cli.fuzzy_selector import (
    Column,
    CompletionProbe,
    PollEvent,
    PollingConfig,
    RefreshMode,
    RefreshReason,
    SelectionAction,
    SelectorConfig,
    SelectorHooks,
    SelectorRuntime,
    StaticSource,
    fuzzy_match,
)


@dataclass(frozen=True, slots=True)
class Item:
    key: str
    name: str
    status: str = "idle"


class QueueSource:
    def __init__(self, snapshots: Sequence[Sequence[Item]]) -> None:
        self.snapshots = list(snapshots)

    async def load(self) -> Sequence[Item]:
        if len(self.snapshots) > 1:
            return self.snapshots.pop(0)
        return self.snapshots[0]


class DoneProbe(CompletionProbe[Item]):
    def complete(self, current: Item | None) -> bool:
        return current is None or current.status == "done"


class CompleteAction(SelectionAction[Item]):
    id = "complete"
    key = "enter"
    label = "Complete"
    refresh_mode = RefreshMode.POLL

    async def execute(self, items: Sequence[Item]) -> None:
        return None

    def completion_probe(self, item: Item) -> CompletionProbe[Item]:
        return DoneProbe()


class HookRecorder(SelectorHooks[Item]):
    def __init__(self) -> None:
        self.polls: list[PollEvent] = []
        self.timeouts: list[PollEvent] = []

    async def after_poll(self, event: PollEvent) -> None:
        self.polls.append(event)

    async def on_poll_timeout(self, event: PollEvent) -> None:
        self.timeouts.append(event)


def config_for(
    source,
    *,
    actions: tuple[SelectionAction[Item], ...] = (),
    hooks: SelectorHooks[Item] | None = None,
) -> SelectorConfig[Item, str]:
    return SelectorConfig(
        title="test",
        source=source,
        key=lambda item: item.key,
        search_text=lambda item: f"{item.name} {item.status}",
        copy_text=lambda item: item.name,
        columns=(Column(key="name", title="NAME", render=lambda item: item.name),),
        actions=actions,
        hooks=hooks or SelectorHooks(),
        polling=PollingConfig(interval_seconds=0.001, timeout_seconds=0.05),
    )


def test_fuzzy_match_is_subsequence_and_case_insensitive() -> None:
    assert fuzzy_match("ArgoCD/Envoy", "aenv")
    assert fuzzy_match("ArgoCD/Envoy", "ENV")
    assert not fuzzy_match("ArgoCD/Envoy", "zzz")


async def test_filter_sort_and_selection_are_domain_state() -> None:
    items = (
        Item("b", "beta", "idle"),
        Item("a", "alpha", "done"),
    )
    runtime = SelectorRuntime(config_for(StaticSource(items)))
    await runtime.load(RefreshReason.INITIAL)

    runtime.state.query = "alp"
    assert runtime.visible_items() == (items[1],)

    runtime.state.query = ""
    runtime.toggle_sort("name")
    assert runtime.visible_items() == (items[1], items[0])
    runtime.toggle_sort("name")
    assert runtime.visible_items() == (items[0], items[1])

    runtime.state.marked.add("a")
    assert runtime.selected_items("b") == (items[1],)


async def test_polling_action_uses_completion_probe_and_hooks() -> None:
    initial = Item("app", "application", "idle")
    running = Item("app", "application", "running")
    done = Item("app", "application", "done")
    source = QueueSource(((initial,), (running,), (done,)))
    hooks = HookRecorder()
    runtime = SelectorRuntime(
        config_for(source, actions=(CompleteAction(),), hooks=hooks)
    )
    await runtime.load(RefreshReason.INITIAL)

    updates = [
        update
        async for update in runtime.run_action("complete", runtime.state.items)
    ]

    assert updates
    assert runtime.state.items == (done,)
    assert runtime.state.done == {"app"}
    assert runtime.state.pending == set()
    assert runtime.state.timed_out == set()
    assert [event.attempt for event in hooks.polls] == [1, 2]
    assert hooks.polls[-1].completed == 1
    assert hooks.timeouts == []


def test_unknown_action_is_rejected() -> None:
    runtime = SelectorRuntime(config_for(StaticSource(())))
    with pytest.raises(ValueError, match="unknown selector action"):
        runtime.action("missing")
