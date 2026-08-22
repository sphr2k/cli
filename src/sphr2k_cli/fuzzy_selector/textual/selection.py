from __future__ import annotations

from collections.abc import Callable, Hashable, Sequence

from ..model import AcceptBinding, Column, SelectorBindings, SelectorConfig
from ..runtime import StaticSource
from .app import FuzzySelectorApp


def select_many[T, K: Hashable](
    items: Sequence[T],
    *,
    key: Callable[[T], K],
    label: Callable[[T], str],
    title: str = "Select",
    search_text: Callable[[T], str] | None = None,
) -> tuple[T, ...]:
    if not items:
        return ()
    config = SelectorConfig(
        title=title,
        source=StaticSource(items),
        key=key,
        search_text=search_text or label,
        copy_text=label,
        columns=(Column(key="item", title="ITEM", render=label),),
        accept=AcceptBinding(),
        multi_select=True,
        bindings=SelectorBindings(copy=None),
    )
    return FuzzySelectorApp(config).run() or ()


def select_one[T, K: Hashable](
    items: Sequence[T],
    *,
    key: Callable[[T], K],
    label: Callable[[T], str],
    title: str = "Select",
    search_text: Callable[[T], str] | None = None,
) -> T | None:
    if not items:
        return None
    config = SelectorConfig(
        title=title,
        source=StaticSource(items),
        key=key,
        search_text=search_text or label,
        copy_text=label,
        columns=(Column(key="item", title="ITEM", render=label),),
        accept=AcceptBinding(),
        multi_select=False,
        bindings=SelectorBindings(copy=None),
    )
    selected = FuzzySelectorApp(config).run()
    return selected[0] if selected else None
