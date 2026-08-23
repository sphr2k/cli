from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Hashable, Sequence
from dataclasses import dataclass, field
from enum import Enum, auto
from typing import ClassVar, Protocol, Self


class RefreshMode(Enum):
    NONE = auto()
    ONCE = auto()
    POLL = auto()


class RefreshReason(Enum):
    INITIAL = auto()
    USER = auto()
    ACTION = auto()
    POLL = auto()
    IDLE = auto()


@dataclass(frozen=True, slots=True)
class Cell:
    value: str
    style: str | None = None


class Sortable(Protocol):
    """A value orderable with ``<`` — the requirement for column sort keys.

    ``str``, ``int``, ``float``, and ``datetime`` all conform. The value
    returned by ``Column.sort_key`` must be comparable with ``<``; mixing
    incomparable types raises ``TypeError`` from ``sorted`` at runtime.
    """

    def __lt__(self, other: Self, /) -> bool: ...


@dataclass(frozen=True, slots=True)
class Column[T]:
    key: str
    title: str
    render: Callable[[T], str]
    style: Callable[[T], str | None] | None = None
    width: int | None = None
    sortable: bool = True
    # Display-independent sort projection (e.g. int, datetime, str). When
    # omitted, sorting uses the case-insensitive rendered text.
    sort_key: Callable[[T], Sortable] | None = None

    def cell(self, item: T) -> Cell:
        style = self.style(item) if self.style is not None else None
        return Cell(self.render(item), style)


class ItemSource[T](Protocol):
    async def load(self) -> Sequence[T]: ...


class ProbeState(Enum):
    """Terminal/pending outcomes of a completion probe evaluation.

    - ``PENDING``: the operation is still in progress; keep polling.
    - ``SUCCEEDED``: the operation reached its desired end state.
    - ``FAILED``: the operation reached a terminal error state (not retried).
    """

    PENDING = auto()
    SUCCEEDED = auto()
    FAILED = auto()


@dataclass(frozen=True, slots=True)
class ProbeResult:
    """The outcome of one completion probe evaluation.

    ``message`` is an optional human-readable detail (e.g. "item removed",
    "task failed") that consumers may surface.
    """

    state: ProbeState
    message: str | None = None


class CompletionProbe[T](Protocol):
    """A polling completion probe (structural typing, PEP 544).

    Implement ``probe`` on any class WITHOUT inheriting from this one — the
    framework checks the shape, not the base class. This is a single-method
    interface with no shared behavior, so a ``Protocol`` is the idiomatic
    choice (design note D6). Contrast with :class:`SelectionAction`, which
    stays an ABC because it provides default method implementations.
    """

    def probe(self, current: T | None) -> ProbeResult: ...


class SelectionAction[T](ABC):
    """A user-invokable action on selected items.

    Retained as an ABC (not a Protocol) because it provides genuinely useful
    shared behavior — ``confirmation()`` and ``completion_probe()`` both default
    to ``None`` — plus a controlled class-attribute contract (``id``, ``key``,
    ``label``, ``refresh_mode``). A Protocol cannot supply those defaults, so
    converting would push boilerplate into every consumer (design note D6).
    """

    id: ClassVar[str]
    key: ClassVar[str]
    label: ClassVar[str]
    refresh_mode: ClassVar[RefreshMode] = RefreshMode.ONCE

    def confirmation(self, items: Sequence[T]) -> str | None:
        return None

    def completion_probe(self, item: T) -> CompletionProbe[T] | None:
        return None

    @abstractmethod
    async def execute(self, items: Sequence[T]) -> None: ...


@dataclass(frozen=True, slots=True)
class PollingConfig:
    interval_seconds: float = 1.0
    timeout_seconds: float = 30.0
    idle_refresh_seconds: float | None = None

    def __post_init__(self) -> None:
        if self.interval_seconds <= 0:
            raise ValueError("poll interval must be positive")
        if self.timeout_seconds <= 0:
            raise ValueError("poll timeout must be positive")
        if self.idle_refresh_seconds is not None and self.idle_refresh_seconds <= 0:
            raise ValueError("idle refresh interval must be positive")


@dataclass(frozen=True, slots=True)
class SelectorBindings:
    toggle_mark: str = "tab"
    copy: str | None = "c"
    help: str = "?"
    quit: tuple[str, ...] = ("q", "ctrl+c")
    backspace: str = "backspace"
    clear_filter: str = "escape"


@dataclass(frozen=True, slots=True)
class AcceptBinding:
    key: str = "enter"
    label: str = "Select"


@dataclass(frozen=True, slots=True)
class RefreshEvent[T]:
    reason: RefreshReason
    items: tuple[T, ...]


@dataclass(frozen=True, slots=True)
class ActionEvent[T]:
    action_id: str
    items: tuple[T, ...]


@dataclass(frozen=True, slots=True)
class PollEvent:
    action_id: str
    attempt: int
    pending: int
    succeeded: int = 0
    failed: int = 0
    timed_out: bool = False


class SelectorHooks[T]:
    """Optional lifecycle hooks. Subclass and override only what you need.

    Every method is a no-op by default, so consumers inherit and override a
    subset. This "base class with defaults" pattern is more ergonomic than a
    Protocol here (a Protocol would force consumers to implement every hook).
    """

    async def before_refresh(self, event: RefreshEvent[T]) -> None:
        return None

    async def after_refresh(self, event: RefreshEvent[T]) -> None:
        return None

    async def before_action(self, event: ActionEvent[T]) -> None:
        return None

    async def after_action(self, event: ActionEvent[T]) -> None:
        return None

    async def after_poll(self, event: PollEvent) -> None:
        return None

    async def on_poll_timeout(self, event: PollEvent) -> None:
        return None

    async def on_error(self, error: Exception) -> None:
        return None


@dataclass(frozen=True, slots=True)
class SelectorConfig[T, K: Hashable]:
    title: str
    source: ItemSource[T]
    key: Callable[[T], K]
    search_text: Callable[[T], str]
    copy_text: Callable[[T], str]
    columns: tuple[Column[T], ...]
    actions: tuple[SelectionAction[T], ...] = ()
    subtitle: str = ""
    hooks: SelectorHooks[T] = field(default_factory=lambda: SelectorHooks[T]())
    polling: PollingConfig = field(default_factory=PollingConfig)
    bindings: SelectorBindings = field(default_factory=SelectorBindings)
    accept: AcceptBinding | None = None
    multi_select: bool = True
    mark_glyph: str = "*"
    done_glyph: str = "✓"
    failed_glyph: str = "✗"
    timeout_glyph: str = "!"
    spinner: str = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
    help_lines: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.columns:
            raise ValueError("selector requires at least one column")
        if not self.spinner:
            raise ValueError("spinner must not be empty")

        column_keys = tuple(column.key for column in self.columns)
        if len(column_keys) != len(set(column_keys)):
            raise ValueError("column keys must be unique")

        action_ids = tuple(action.id for action in self.actions)
        if len(action_ids) != len(set(action_ids)):
            raise ValueError("action ids must be unique")

        action_keys = tuple(action.key for action in self.actions)
        if len(action_keys) != len(set(action_keys)):
            raise ValueError("action bindings must be unique")

        framework_keys = self._framework_key_sequence()
        if len(framework_keys) != len(set(framework_keys)):
            raise ValueError("framework bindings must be unique")

        if set(action_keys) & self._framework_keys():
            raise ValueError("action binding conflicts with a framework binding")

    def _framework_key_sequence(self) -> tuple[str, ...]:
        bindings = self.bindings
        keys = (*bindings.quit, bindings.help, bindings.backspace, bindings.clear_filter)
        if self.multi_select:
            keys = (*keys, bindings.toggle_mark)
        if bindings.copy is not None:
            keys = (*keys, bindings.copy)
        if self.accept is not None:
            keys = (*keys, self.accept.key)
        return keys

    def _framework_keys(self) -> set[str]:
        return set(self._framework_key_sequence())
