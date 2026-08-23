from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field


@dataclass(slots=True)
class SelectorState[T, K: Hashable]:
    items: tuple[T, ...] = ()
    query: str = ""
    marked: set[K] = field(default_factory=lambda: set[K]())
    sort_column: str | None = None
    sort_reverse: bool = False
    pending: set[K] = field(default_factory=lambda: set[K]())
    done: set[K] = field(default_factory=lambda: set[K]())
    failed: set[K] = field(default_factory=lambda: set[K]())
    timed_out: set[K] = field(default_factory=lambda: set[K]())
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
        self.failed.clear()
        self.timed_out.clear()
