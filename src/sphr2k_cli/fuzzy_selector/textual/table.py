"""Table presentation and row-key bookkeeping for the selector TUI.

Owns the mapping from domain item keys to Textual row ids and the rendering of
activity/mark/column cells. The app keeps the :class:`TablePresenter` instance
so the spinner can look up row ids for pending items.
"""

from __future__ import annotations

from collections.abc import Hashable

from rich.text import Text
from textual.widgets import DataTable

from ..model import Column, SelectorConfig
from ..runtime import SelectorRuntime


class TablePresenter[T, K: Hashable]:
    def __init__(self, config: SelectorConfig[T, K]) -> None:
        self._config = config
        self._row_id_by_key: dict[K, str] = {}

    @property
    def row_id_by_key(self) -> dict[K, str]:
        return self._row_id_by_key

    def render(
        self,
        table: DataTable[Text],
        runtime: SelectorRuntime[T, K],
        spin_index: int,
    ) -> None:
        table.clear(columns=False)
        if not table.columns:
            table.add_column("", key="__activity", width=1)
            if self._config.multi_select:
                table.add_column(" ", key="__mark", width=1)
            for column in self._config.columns:
                table.add_column(column.title, key=column.key, width=column.width)

        visible = runtime.visible_items()
        self._row_id_by_key.clear()
        for index, item in enumerate(visible):
            self._add_row(table, index, item, runtime, spin_index)

    def _add_row(
        self,
        table: DataTable[Text],
        index: int,
        item: T,
        runtime: SelectorRuntime[T, K],
        spin_index: int,
    ) -> None:
        key = self._config.key(item)
        row_id = f"row:{index}"
        self._row_id_by_key[key] = row_id
        cells: list[Text] = [self._activity_cell(key, runtime, spin_index)]
        if self._config.multi_select:
            mark = self._config.mark_glyph if key in runtime.state.marked else " "
            cells.append(Text(mark, style="bold"))
        cells.extend(self._column_cell(column, item) for column in self._config.columns)
        table.add_row(*cells, key=row_id)

    def _activity_cell(
        self,
        key: K,
        runtime: SelectorRuntime[T, K],
        spin_index: int,
    ) -> Text:
        state = runtime.state
        if key in state.pending:
            return Text(self._config.spinner[spin_index], style="cyan")
        if key in state.failed:
            return Text(self._config.failed_glyph, style="red")
        if key in state.timed_out:
            return Text(self._config.timeout_glyph, style="yellow")
        if key in state.done:
            return Text(self._config.done_glyph, style="green")
        return Text(" ")

    @staticmethod
    def _column_cell(column: Column[T], item: T) -> Text:
        cell = column.cell(item)
        return Text(cell.value, style=cell.style or "")
