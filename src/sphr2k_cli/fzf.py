from collections.abc import Callable, Iterable
from typing import Any

from iterfzf import iterfzf


def _labels(items, fmt):
    return [fmt(i) if fmt else str(i) for i in items]


def select_multi(
    items: Iterable[Any],
    *,
    prompt: str = "",
    header: str = "",
    fmt: Callable[[Any], str] | None = None,
) -> list[Any]:
    items = list(items)
    if not items:
        return []
    labels = _labels(items, fmt)
    chosen = list(iterfzf(labels, multi=True, prompt=prompt, header=header))
    return [dict(zip(labels, items))[c] for c in chosen]


def select_one(
    items: Iterable[Any],
    *,
    prompt: str = "",
    header: str = "",
    fmt: Callable[[Any], str] | None = None,
) -> Any | None:
    items = list(items)
    if not items:
        return None
    labels = _labels(items, fmt)
    chosen = iterfzf(labels, prompt=prompt, header=header)
    if not chosen:
        return None
    return dict(zip(labels, items))[chosen]
