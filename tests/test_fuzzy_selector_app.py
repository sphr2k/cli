from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

from rich.text import Text
from textual.widgets import DataTable

from sphr2k_cli.fuzzy_selector import (
    Column,
    CompletionProbe,
    FuzzySelectorApp,
    ProbeResult,
    ProbeState,
    RefreshMode,
    SelectionAction,
    SelectorConfig,
    StaticSource,
)
from sphr2k_cli.fuzzy_selector.textual import HelpScreen


@dataclass(frozen=True, slots=True)
class Item:
    key: str
    name: str


class CaptureAction(SelectionAction[Item]):
    id = "capture"
    key = "enter"
    label = "Capture"
    refresh_mode = RefreshMode.NONE

    def __init__(self) -> None:
        self.calls: list[tuple[str, ...]] = []

    async def execute(self, items: Sequence[Item]) -> None:
        self.calls.append(tuple(item.key for item in items))


def make_app(
    action: SelectionAction[Item] | None = None,
    *,
    clipboard: Callable[[str], bool] | None = None,
) -> FuzzySelectorApp[Item, str]:
    items = (Item("a", "alpha"), Item("b", "beta"))
    config = SelectorConfig(
        title="items",
        source=StaticSource(items),
        key=lambda item: item.key,
        search_text=lambda item: item.name,
        copy_text=lambda item: item.name,
        columns=(Column(key="name", title="NAME", render=lambda item: item.name),),
        actions=(action,) if action is not None else (),
    )
    return FuzzySelectorApp(config, clipboard=clipboard)


async def test_mount_filter_and_mark() -> None:
    app = make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        assert table.row_count == 2

        await pilot.press("a", "l", "p")
        await pilot.pause()
        assert table.row_count == 1

        await pilot.press("escape", "tab")
        await pilot.pause()
        assert app.runtime.state.marked == {"a"}


async def test_registered_action_runs_for_marked_selection() -> None:
    action = CaptureAction()
    app = make_app(action)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("tab", "enter")
        await pilot.pause()
        assert action.calls == [("a",)]


async def test_copy_uses_configured_projection() -> None:
    copied: list[str] = []

    def capture(text: str) -> bool:
        copied.append(text)
        return True

    app = make_app(clipboard=capture)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("c")
        await pilot.pause()
        assert copied == ["alpha"]


async def test_help_is_generated_from_bindings() -> None:
    action = CaptureAction()
    app = make_app(action)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("?")
        await pilot.pause()
        assert isinstance(app.screen, HelpScreen)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, HelpScreen)


async def test_configured_binding_overrides_focused_widget() -> None:
    # The DataTable is focused. Textual's default `tab` handling would move
    # focus to the next widget. The selector's configured `tab` -> toggle_mark
    # binding is installed with priority and MUST win over that default.
    app = make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.focus()
        await pilot.pause()
        assert app.focused is table
        assert app.runtime.state.marked == set()

        await pilot.press("tab")
        await pilot.pause()

        # toggle_mark fired (cursor row marked) and focus stayed on the table.
        assert app.runtime.state.marked == {"a"}
        assert app.focused is table


class FailProbe(CompletionProbe[Item]):
    def probe(self, current: Item | None) -> ProbeResult:
        if current is None:
            return ProbeResult(ProbeState.SUCCEEDED)
        return ProbeResult(ProbeState.FAILED, "boom")


class FailAction(SelectionAction[Item]):
    id = "fail"
    key = "enter"
    label = "Fail"
    refresh_mode = RefreshMode.POLL

    async def execute(self, items: Sequence[Item]) -> None:
        return None

    def completion_probe(self, item: Item) -> CompletionProbe[Item]:
        return FailProbe()


async def test_failed_activity_renders_failed_glyph() -> None:
    items = (Item("a", "alpha"),)
    config = SelectorConfig(
        title="items",
        source=StaticSource(items),
        key=lambda item: item.key,
        search_text=lambda item: item.name,
        copy_text=lambda item: item.name,
        columns=(Column(key="name", title="NAME", render=lambda item: item.name),),
        actions=(FailAction(),),
    )
    app = FuzzySelectorApp(config)
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("tab", "enter")
        for _ in range(50):
            await pilot.pause()
            if app.runtime.state.failed:
                break
        await pilot.pause()  # let the worker render the failed state

        assert app.runtime.state.failed == {"a"}
        assert app.runtime.state.status == "Fail: 1 failed"
        table = app.query_one(DataTable)
        cell = table.get_cell("row:0", "__activity")
        assert cell is not None
        assert cell.plain == "✗"


async def test_backspace_edits_query() -> None:
    app = make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("a", "l", "p")
        await pilot.pause()
        assert app.runtime.state.query == "alp"
        await pilot.press("backspace")
        await pilot.pause()
        assert app.runtime.state.query == "al"


async def test_escape_clears_query() -> None:
    app = make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("a", "l", "p")
        await pilot.pause()
        assert app.runtime.state.query == "alp"
        await pilot.press("escape")
        await pilot.pause()
        assert app.runtime.state.query == ""


async def test_sorting_via_table_header() -> None:
    app = make_app()
    async with app.run_test() as pilot:
        await pilot.pause()
        table = app.query_one(DataTable)
        table.post_message(DataTable.HeaderSelected(table, "name", 0, Text("NAME")))
        await pilot.pause()
        assert app.runtime.state.sort_column == "name"
        assert app.runtime.state.sort_reverse is False
        # Clicking the same header again reverses the sort.
        table.post_message(DataTable.HeaderSelected(table, "name", 0, Text("NAME")))
        await pilot.pause()
        assert app.runtime.state.sort_reverse is True


class ErrorAction(SelectionAction[Item]):
    id = "error"
    key = "enter"
    label = "Error"
    refresh_mode = RefreshMode.NONE

    async def execute(self, items: Sequence[Item]) -> None:
        raise RuntimeError("boom")


async def test_action_error_surfaces_without_crashing() -> None:
    app = make_app(ErrorAction())
    async with app.run_test() as pilot:
        await pilot.pause()
        await pilot.press("tab", "enter")
        for _ in range(50):
            await pilot.pause()
            if app.runtime.state.status:
                break
        # The TUI stays alive and surfaces the backend error in the status line.
        assert "boom" in app.runtime.state.status
        assert app.is_running
