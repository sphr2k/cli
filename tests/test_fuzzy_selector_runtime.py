from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass

import pytest

from sphr2k_cli.fuzzy_selector import (
    ActionEvent,
    Column,
    CompletionProbe,
    PollEvent,
    PollingConfig,
    RefreshEvent,
    RefreshMode,
    RefreshReason,
    SelectionAction,
    SelectorBindings,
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


class BlockingAction(SelectionAction[Item]):
    id = "blocking"
    key = "b"
    label = "Blocking"
    refresh_mode = RefreshMode.NONE

    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def execute(self, items: Sequence[Item]) -> None:
        self.started.set()
        await self.release.wait()


class BlockingSource:
    def __init__(self, items: Sequence[Item]) -> None:
        self.items = tuple(items)
        self.active = 0
        self.max_active = 0
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def load(self) -> Sequence[Item]:
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self.started.set()
        await self.release.wait()
        self.active -= 1
        return self.items


class HookRecorder(SelectorHooks[Item]):
    def __init__(self) -> None:
        self.polls: list[PollEvent] = []
        self.timeouts: list[PollEvent] = []
        self.lifecycle: list[str] = []

    async def before_refresh(self, event: RefreshEvent[Item]) -> None:
        self.lifecycle.append(f"before_refresh:{event.reason.name}")

    async def after_refresh(self, event: RefreshEvent[Item]) -> None:
        self.lifecycle.append(f"after_refresh:{event.reason.name}")

    async def before_action(self, event: ActionEvent[Item]) -> None:
        self.lifecycle.append("before_action")

    async def after_action(self, event: ActionEvent[Item]) -> None:
        self.lifecycle.append("after_action")

    async def after_poll(self, event: PollEvent) -> None:
        self.polls.append(event)
        self.lifecycle.append("after_poll")

    async def on_poll_timeout(self, event: PollEvent) -> None:
        self.timeouts.append(event)
        self.lifecycle.append("poll_timeout")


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
    assert hooks.lifecycle == [
        "before_refresh:INITIAL",
        "after_refresh:INITIAL",
        "before_action",
        "after_action",
        "before_refresh:POLL",
        "after_refresh:POLL",
        "after_poll",
        "before_refresh:POLL",
        "after_refresh:POLL",
        "after_poll",
    ]


async def test_poll_timeout_is_not_success() -> None:
    item = Item("app", "application", "running")
    hooks = HookRecorder()
    runtime = SelectorRuntime(
        SelectorConfig(
            title="test",
            source=StaticSource((item,)),
            key=lambda value: value.key,
            search_text=lambda value: value.name,
            copy_text=lambda value: value.name,
            columns=(Column(key="name", title="NAME", render=lambda value: value.name),),
            actions=(CompleteAction(),),
            hooks=hooks,
            polling=PollingConfig(interval_seconds=0.001, timeout_seconds=0.003),
        )
    )
    await runtime.load(RefreshReason.INITIAL)

    updates = [update async for update in runtime.run_action("complete", (item,))]

    assert updates[-1].name == "COMPLETED"
    assert runtime.state.done == set()
    assert runtime.state.timed_out == {"app"}
    assert runtime.state.pending == set()
    assert runtime.state.busy is False
    assert runtime.state.status == "poll timed out"
    assert len(hooks.timeouts) == 1
    assert hooks.timeouts[0].timed_out is True


async def test_missing_item_uses_probe_semantics() -> None:
    item = Item("app", "application", "running")
    runtime = SelectorRuntime(
        config_for(QueueSource(((item,), ())), actions=(CompleteAction(),))
    )
    await runtime.load(RefreshReason.INITIAL)

    _ = [update async for update in runtime.run_action("complete", (item,))]

    assert runtime.state.done == {"app"}
    assert runtime.state.timed_out == set()


async def test_cancellation_clears_busy_and_pending_state() -> None:
    item = Item("app", "application")
    action = BlockingAction()
    runtime = SelectorRuntime(config_for(StaticSource((item,)), actions=(action,)))
    await runtime.load(RefreshReason.INITIAL)

    async def consume() -> None:
        _ = [update async for update in runtime.run_action("blocking", (item,))]

    task = asyncio.create_task(consume())
    await action.started.wait()
    assert runtime.state.busy is True
    assert runtime.state.pending == {"app"}
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert runtime.state.busy is False
    assert runtime.state.pending == set()
    assert runtime.state.status == "Blocking cancelled"


async def test_overlapping_action_is_rejected() -> None:
    item = Item("app", "application")
    action = BlockingAction()
    runtime = SelectorRuntime(config_for(StaticSource((item,)), actions=(action,)))
    await runtime.load(RefreshReason.INITIAL)

    async def consume() -> None:
        _ = [update async for update in runtime.run_action("blocking", (item,))]

    first = asyncio.create_task(consume())
    await action.started.wait()
    with pytest.raises(RuntimeError, match="already in progress"):
        await anext(runtime.run_action("blocking", (item,)))
    action.release.set()
    await first


async def test_source_loads_are_serialized() -> None:
    item = Item("app", "application")
    source = BlockingSource((item,))
    runtime = SelectorRuntime(config_for(source))

    first = asyncio.create_task(runtime.load(RefreshReason.IDLE))
    await source.started.wait()
    second = asyncio.create_task(runtime.load(RefreshReason.USER))
    await asyncio.sleep(0)
    assert source.max_active == 1
    source.release.set()
    await asyncio.gather(first, second)
    assert source.max_active == 1


@dataclass(frozen=True, slots=True)
class Process:
    pid: int
    name: str
    cpu: float


class KillProcessAction(SelectionAction[Process]):
    id = "terminate"
    key = "enter"
    label = "Terminate"
    refresh_mode = RefreshMode.NONE

    def __init__(self) -> None:
        self.pids: list[int] = []

    async def execute(self, items: Sequence[Process]) -> None:
        self.pids.extend(process.pid for process in items)


async def test_second_typed_consumer_needs_no_argo_knowledge() -> None:
    processes = (Process(42, "python", 12.5), Process(7, "sshd", 0.1))
    action = KillProcessAction()
    config = SelectorConfig(
        title="processes",
        source=StaticSource(processes),
        key=lambda process: process.pid,
        search_text=lambda process: f"{process.pid} {process.name}",
        copy_text=lambda process: str(process.pid),
        columns=(
            Column(key="pid", title="PID", render=lambda process: str(process.pid)),
            Column(key="name", title="NAME", render=lambda process: process.name),
            Column(key="cpu", title="CPU", render=lambda process: f"{process.cpu:.1f}"),
        ),
        actions=(action,),
    )
    runtime = SelectorRuntime(config)
    await runtime.load(RefreshReason.INITIAL)
    runtime.state.marked.update((42, 7))
    selected = runtime.selected_items(None)
    _ = [update async for update in runtime.run_action("terminate", selected)]

    assert set(action.pids) == {7, 42}
    assert runtime.state.done == {7, 42}


def test_framework_binding_collisions_are_rejected() -> None:
    with pytest.raises(ValueError, match="framework bindings must be unique"):
        SelectorConfig(
            title="test",
            source=StaticSource((Item("a", "alpha"),)),
            key=lambda item: item.key,
            search_text=lambda item: item.name,
            copy_text=lambda item: item.name,
            columns=(Column(key="name", title="NAME", render=lambda item: item.name),),
            bindings=SelectorBindings(help="c", copy="c"),
        )


def test_action_binding_collision_with_framework_is_rejected() -> None:
    with pytest.raises(ValueError, match="action binding conflicts"):
        SelectorConfig(
            title="test",
            source=StaticSource((Item("a", "alpha"),)),
            key=lambda item: item.key,
            search_text=lambda item: item.name,
            copy_text=lambda item: item.name,
            columns=(Column(key="name", title="NAME", render=lambda item: item.name),),
            actions=(CompleteAction(),),
            bindings=SelectorBindings(toggle_mark="enter"),
        )


def test_unknown_action_is_rejected() -> None:
    runtime = SelectorRuntime(config_for(StaticSource(())))
    with pytest.raises(ValueError, match="unknown selector action"):
        runtime.action("missing")
