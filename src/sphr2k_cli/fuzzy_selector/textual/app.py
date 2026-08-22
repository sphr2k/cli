from __future__ import annotations

import unicodedata
from collections.abc import Callable, Hashable

from rich.text import Text
from textual.app import App, ComposeResult
from textual.containers import Container
from textual.events import Key
from textual.timer import Timer
from textual.widgets import DataTable, Footer, Header, Static
from textual.worker import WorkerCancelled

from ..model import Column, RefreshReason, SelectorConfig
from ..runtime import SelectorRuntime
from .clipboard import copy_to_clipboard
from .screens import ConfirmScreen, HelpScreen

_TEXTUAL_KEY_REPLACEMENTS = {
    "solidus": "slash",
    "reverse_solidus": "backslash",
    "commercial_at": "at",
    "hyphen_minus": "minus",
    "plus_sign": "plus",
    "low_line": "underscore",
}


def _textual_key_name(key: str) -> str:
    if len(key) != 1 or key.isalnum():
        return key
    try:
        name = unicodedata.name(key).lower().replace("-", "_").replace(" ", "_")
    except ValueError:
        return key
    return _TEXTUAL_KEY_REPLACEMENTS.get(name, name)


class FuzzySelectorApp[T, K: Hashable](App[tuple[T, ...]]):
    CSS = """
    #filter { dock: top; padding: 0 1; background: $boost; }
    DataTable { height: 1fr; }
    #status { dock: bottom; padding: 0 1; background: $panel; }
    """

    def __init__(
        self,
        config: SelectorConfig[T, K],
        *,
        clipboard: Callable[[str], bool] | None = None,
    ) -> None:
        super().__init__()
        self.config = config
        self.runtime = SelectorRuntime(config)
        self._copy_to_clipboard = clipboard or copy_to_clipboard
        self._spin_index = 0
        self._spin_timer: Timer | None = None
        self._idle_timer: Timer | None = None
        self._row_id_by_key: dict[K, str] = {}

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static("type to filter…", id="filter")
        yield Container(DataTable[Text](cursor_type="row"))
        yield Static("", id="status")
        yield Footer()

    def _bind(self, key: str, action: str, description: str) -> None:
        # Configured selector keys must win over focused-widget bindings such as
        # DataTable's Tab handling. Textual's public dynamic bind API currently
        # doesn't expose priority, while its binding map does.
        self._bindings.bind(
            _textual_key_name(key), action, description, priority=True
        )

    async def on_mount(self) -> None:
        self.title = self.config.title
        self.sub_title = self.config.subtitle
        self._install_bindings()
        self.runtime.state.busy = True
        self.runtime.state.status = "loading…"
        self._start_spinner()
        try:
            await self.runtime.load(RefreshReason.INITIAL)
        finally:
            self.runtime.state.busy = False
            self.runtime.state.status = ""
            self._stop_spinner()
        self._render()
        self.query_one(DataTable[Text]).focus()
        self._install_idle_refresh()

    def _install_bindings(self) -> None:
        bindings = self.config.bindings
        if self.config.multi_select:
            self._bind(bindings.toggle_mark, "toggle_mark", "Mark row")
        if bindings.copy is not None:
            self._bind(bindings.copy, "copy_selected", "Copy")
        self._bind(bindings.help, "show_help", "Help")
        for key in bindings.quit:
            self._bind(key, "quit_selector", "Quit")
        if self.config.accept is not None:
            self._bind(
                self.config.accept.key,
                "accept",
                self.config.accept.label,
            )
        for action in self.runtime.actions:
            self._bind(
                action.key,
                f"run_registered({action.id!r})",
                action.label,
            )

    def _install_idle_refresh(self) -> None:
        interval = self.config.polling.idle_refresh_seconds
        if interval is not None:
            self._idle_timer = self.set_interval(interval, self._idle_refresh)

    async def _idle_refresh(self) -> None:
        if self.runtime.state.busy:
            return
        await self.runtime.load(RefreshReason.IDLE)
        self._render()

    def on_key(self, event: Key) -> None:
        if event.key in self._reserved_keys():
            return

        handlers: dict[str, Callable[[], None]] = {
            self.config.bindings.backspace: self._backspace,
            self.config.bindings.clear_filter: self._clear_filter,
        }
        handler = handlers.get(event.key)
        if handler is not None:
            handler()
            event.stop()
            return

        if len(event.key) == 1 and event.key.isprintable():
            self.runtime.state.query += event.key
            self._render()
            event.stop()

    def _reserved_keys(self) -> set[str]:
        keys = {action.key for action in self.runtime.actions}
        keys.update(self.config.bindings.quit)
        keys.add(self.config.bindings.help)
        if self.config.multi_select:
            keys.add(self.config.bindings.toggle_mark)
        if self.config.bindings.copy is not None:
            keys.add(self.config.bindings.copy)
        if self.config.accept is not None:
            keys.add(self.config.accept.key)
        return keys

    def _backspace(self) -> None:
        self.runtime.state.query = self.runtime.state.query[:-1]
        self._render()

    def _clear_filter(self) -> None:
        self.runtime.state.query = ""
        self._render()

    def _render(self) -> None:
        table = self.query_one(DataTable[Text])
        table.clear(columns=False)
        if not table.columns:
            table.add_column("", key="__activity", width=1)
            if self.config.multi_select:
                table.add_column(" ", key="__mark", width=1)
            for column in self.config.columns:
                table.add_column(column.title, key=column.key, width=column.width)

        visible = self.runtime.visible_items()
        self._row_id_by_key.clear()
        for index, item in enumerate(visible):
            self._add_row(table, index, item)

        prompt = self.runtime.state.query or "type to filter…"
        self.query_one("#filter", Static).update(
            f"filter: {prompt}  ({len(visible)}/{len(self.runtime.state.items)})"
        )
        self._paint_status()

    def _add_row(self, table: DataTable[Text], index: int, item: T) -> None:
        key = self.config.key(item)
        row_id = f"row:{index}"
        self._row_id_by_key[key] = row_id
        cells: list[Text] = [self._activity_cell(key)]
        if self.config.multi_select:
            mark = self.config.mark_glyph if key in self.runtime.state.marked else " "
            cells.append(Text(mark, style="bold"))
        cells.extend(self._column_cell(column, item) for column in self.config.columns)
        table.add_row(*cells, key=row_id)

    def _activity_cell(self, key: K) -> Text:
        state = self.runtime.state
        if key in state.pending:
            return Text(self.config.spinner[self._spin_index], style="cyan")
        if key in state.timed_out:
            return Text(self.config.timeout_glyph, style="yellow")
        if key in state.done:
            return Text(self.config.done_glyph, style="green")
        return Text(" ")

    @staticmethod
    def _column_cell(column: Column[T], item: T) -> Text:
        cell = column.cell(item)
        return Text(cell.value, style=cell.style or "")

    def _cursor_key(self) -> K | None:
        visible = self.runtime.visible_items()
        index = self.query_one(DataTable[Text]).cursor_row
        if not 0 <= index < len(visible):
            return None
        return self.config.key(visible[index])

    def _selected_items(self) -> tuple[T, ...]:
        return self.runtime.selected_items(self._cursor_key())

    def action_toggle_mark(self) -> None:
        key = self._cursor_key()
        if key is None:
            return
        table = self.query_one(DataTable[Text])
        current_row = table.cursor_row
        self.runtime.state.toggle_mark(key)
        self._render()
        next_row = current_row + 1
        if next_row < table.row_count:
            table.move_cursor(row=next_row)

    def action_copy_selected(self) -> None:
        items = self._selected_items()
        if not items:
            self._status("nothing selected")
            return
        payload = "\n".join(self.config.copy_text(item) for item in items)
        message = (
            f"copied {len(items)} item(s)"
            if self._copy_to_clipboard(payload)
            else "copy failed"
        )
        self._status(message)

    def action_show_help(self) -> None:
        self.push_screen(HelpScreen(self._help_lines()))

    def _help_lines(self) -> tuple[str, ...]:
        lines = [self.config.title, ""]
        lines.extend(f"{action.key:<12} {action.label}" for action in self.runtime.actions)
        if self.config.accept is not None:
            lines.append(f"{self.config.accept.key:<12} {self.config.accept.label}")
        if self.config.multi_select:
            lines.append(f"{self.config.bindings.toggle_mark:<12} Mark row")
        if self.config.bindings.copy is not None:
            lines.append(f"{self.config.bindings.copy:<12} Copy selected")
        lines.extend(
            (
                "Type         fuzzy filter",
                f"{self.config.bindings.backspace:<12} Delete filter character",
                f"{self.config.bindings.clear_filter:<12} Clear filter",
                f"{self.config.bindings.help:<12} Help",
                f"{' / '.join(self.config.bindings.quit):<12} Quit",
                "",
                "Click a column header to sort.",
            )
        )
        lines.extend(self.config.help_lines)
        return tuple(lines)

    def action_quit_selector(self) -> None:
        self.exit()

    def action_accept(self) -> None:
        items = self._selected_items()
        if not items:
            self._status("nothing selected")
            return
        self.exit(items)

    def action_run_registered(self, action_id: str) -> None:
        if self.runtime.state.busy:
            self._status("another selector operation is already in progress")
            return
        items = self._selected_items()
        if not items:
            self._status("nothing selected")
            return
        action = self.runtime.action(action_id)
        confirmation = action.confirmation(items)
        if confirmation is None:
            self.run_worker(self._run_action(action_id, items), group="selector-action")
            return
        self.push_screen(
            ConfirmScreen(confirmation),
            lambda confirmed: self._confirmed_action(confirmed, action_id, items),
        )

    def _confirmed_action(
        self,
        confirmed: bool | None,
        action_id: str,
        items: tuple[T, ...],
    ) -> None:
        if confirmed:
            if self.runtime.state.busy:
                self._status("another selector operation is already in progress")
                return
            self.run_worker(self._run_action(action_id, items), group="selector-action")

    async def _run_action(self, action_id: str, items: tuple[T, ...]) -> None:
        self._start_spinner()
        try:
            async for _ in self.runtime.run_action(action_id, items):
                self._render()
        except WorkerCancelled:
            return
        except Exception as error:  # UI boundary: surface backend failures as status
            self._status(str(error))
            return
        finally:
            self._stop_spinner()
        self._render()
        self.set_timer(2.0, self._clear_activity)

    def _start_spinner(self) -> None:
        self._spin_index = 0
        if self._spin_timer is None:
            self._spin_timer = self.set_interval(0.1, self._spin_tick)

    def _stop_spinner(self) -> None:
        if self._spin_timer is not None:
            self._spin_timer.stop()
            self._spin_timer = None
        self._spin_index = 0

    def _spin_tick(self) -> None:
        self._spin_index = (self._spin_index + 1) % len(self.config.spinner)
        table = self.query_one(DataTable[Text])
        for key in self.runtime.state.pending:
            row_id = self._row_id_by_key.get(key)
            if row_id is not None:
                table.update_cell(
                    row_id,
                    "__activity",
                    Text(self.config.spinner[self._spin_index], style="cyan"),
                )
        self._paint_status()

    def _paint_status(self) -> None:
        glyph = (
            self.config.spinner[self._spin_index]
            if self.runtime.state.busy
            else " "
        )
        self.query_one("#status", Static).update(f"{glyph} {self.runtime.state.status}")

    def _status(self, message: str) -> None:
        self.runtime.state.status = message
        self._paint_status()
        self.set_timer(2.5, self._clear_status)

    def _clear_status(self) -> None:
        self.runtime.state.status = ""
        self._paint_status()

    def _clear_activity(self) -> None:
        self.runtime.state.clear_activity()
        self._render()

    def on_data_table_header_selected(self, event: DataTable.HeaderSelected) -> None:
        self.runtime.toggle_sort(str(event.column_key))
        self._render()
