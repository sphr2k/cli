from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from textual.widgets import DataTable

from sphr2k_cli.fuzzy_selector import (
    Column,
    FuzzySelectorApp,
    RefreshMode,
    SelectionAction,
    SelectorConfig,
    StaticSource,
)
from sphr2k_cli.fuzzy_selector import textual as textual_module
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


def make_app(action: CaptureAction | None = None) -> FuzzySelectorApp[Item, str]:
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
    return FuzzySelectorApp(config)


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


async def test_copy_uses_configured_projection(monkeypatch) -> None:
    copied: list[str] = []
    monkeypatch.setattr(
        textual_module,
        "copy_to_clipboard",
        lambda text: not copied.append(text),
    )
    app = make_app()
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
