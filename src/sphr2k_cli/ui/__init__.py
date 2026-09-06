"""Typed terminal presentation primitives for command-line operations."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from rich.console import Console
from rich.text import Text


@dataclass(frozen=True)
class Theme:
    heading: str = "bold bright_blue"
    label: str = "dim"
    value: str = "cyan"
    muted: str = "dim"
    success: str = "green"
    warning: str = "yellow"
    error: str = "red"
    accent: str = "bright_yellow"


DEFAULT_THEME = Theme()


class RiskLevel(StrEnum):
    INFO = "info"
    WARNING = "warning"
    BLOCKING = "blocking"


@dataclass(frozen=True)
class Risk:
    level: RiskLevel
    message: str


@dataclass(frozen=True)
class ChangeSet:
    added: int = 0
    modified: int = 0
    deleted: int = 0
    paths: tuple[str, ...] = ()
    omitted_paths: int = 0


@dataclass(frozen=True)
class OperationPlan:
    title: str
    context: tuple[tuple[str, str], ...] = ()
    changes: ChangeSet = field(default_factory=ChangeSet)
    risks: tuple[Risk, ...] = ()


@dataclass(frozen=True)
class OperationResult:
    ok: bool
    message: str = ""
    dry_run: bool = False
    context: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Header:
    """A command title followed by aligned, safe context values."""

    title: str
    context: tuple[tuple[str, str], ...] = ()

    def render(self, console: Console, *, theme: Theme = DEFAULT_THEME) -> None:
        console.print(Text(self.title, style=theme.heading))
        for label, value in self.context:
            console.print(_line(label, value, theme))


@dataclass(frozen=True)
class Progress:
    """A completed read-only phase line for long-running operations."""

    phase: str

    def complete(
        self,
        console: Console,
        label: str,
        value: str = "",
        *,
        theme: Theme = DEFAULT_THEME,
    ) -> None:
        section(console, self.phase, theme=theme)
        line = Text("  ✓ ", style=theme.success)
        line.append(label.ljust(28), style=theme.label)
        if value:
            line.append(value, style=theme.value)
        console.print(line)


@dataclass(frozen=True)
class EventStream:
    """Present external tool output as visible, consistently styled events."""

    def write(self, console: Console, message: str, *, theme: Theme = DEFAULT_THEME) -> None:
        line = Text("  ✓ ", style=theme.success)
        line.append(message, style=theme.muted)
        console.print(line)


@dataclass(frozen=True)
class GroupedList:
    """A compact list grouped by a domain heading such as an Argo wave."""

    title: str
    groups: tuple[tuple[str, tuple[str, ...]], ...]

    def render(self, console: Console, *, theme: Theme = DEFAULT_THEME) -> None:
        section(console, self.title, theme=theme)
        for group, items in self.groups:
            console.print(Text(f"  {group}", style=theme.accent))
            for item in items:
                line = Text("    ✓ ", style=theme.success)
                line.append(item, style=theme.value)
                console.print(line)


def _line(label: str, value: str, theme: Theme) -> Text:
    line = Text("  ")
    line.append(label.ljust(18), style=theme.label)
    line.append(value, style=theme.value)
    return line


def section(console: Console, title: str, *, theme: Theme = DEFAULT_THEME) -> None:
    console.print()
    console.print(Text(title, style=theme.heading))


def status_line(
    console: Console,
    label: str,
    value: str = "",
    *,
    state: RiskLevel = RiskLevel.INFO,
    theme: Theme = DEFAULT_THEME,
) -> None:
    symbol, style = {
        RiskLevel.INFO: ("•", theme.value),
        RiskLevel.WARNING: ("!", theme.warning),
        RiskLevel.BLOCKING: ("×", theme.error),  # noqa: RUF001 - intentional status glyph
    }[state]
    line = Text(f"  {symbol} ", style=style)
    line.append(label.ljust(18), style=theme.label)
    if value:
        line.append(value, style=theme.value if state == RiskLevel.INFO else style)
    console.print(line)


def render_plan(console: Console, plan: OperationPlan, *, theme: Theme = DEFAULT_THEME) -> None:
    console.print(Text(plan.title, style=theme.heading))
    for label, value in plan.context:
        console.print(_line(label, value, theme))
    changes = plan.changes
    if any((changes.added, changes.modified, changes.deleted)):
        section(console, "Changes", theme=theme)
        status_line(console, "added", f"+{changes.added}", theme=theme)
        status_line(console, "modified", f"~{changes.modified}", theme=theme)
        level = RiskLevel.WARNING if changes.deleted else RiskLevel.INFO
        status_line(console, "deleted", f"-{changes.deleted}", state=level, theme=theme)
        for path in changes.paths:
            console.print(Text(f"    {path}", style=theme.muted))
        if changes.omitted_paths:
            console.print(Text(f"    … {changes.omitted_paths} more", style=theme.muted))
    if plan.risks:
        section(console, "Risks", theme=theme)
        for risk in plan.risks:
            status_line(console, risk.message, state=risk.level, theme=theme)


def run_operation(
    plan: OperationPlan,
    execute: Callable[[], OperationResult | None],
    *,
    yes: bool,
    dry_run: bool,
    interactive: bool,
    console: Console | None = None,
    err_console: Console | None = None,
) -> OperationResult:
    if console is not None:
        render_plan(console, plan)
    blocker = next((risk for risk in plan.risks if risk.level == RiskLevel.BLOCKING), None)
    if blocker is not None:
        return OperationResult(False, blocker.message)
    if dry_run:
        if console is not None:
            section(console, "Result")
            status_line(console, "dry run", "no changes made")
        return OperationResult(True, "dry run", dry_run=True)
    if not yes and not interactive:
        return OperationResult(False, "refusing to mutate without --yes in non-interactive mode")
    if not yes:
        if err_console is None:
            return OperationResult(False, "confirmation required")
        err_console.print(Text(f"Proceed with {plan.title}? [y/N]: ", style=DEFAULT_THEME.warning), end="")
        try:
            answer = input().strip().lower()
        except EOFError:
            return OperationResult(False, "operation cancelled")
        if answer not in {"y", "yes"}:
            return OperationResult(False, "operation cancelled")
    result = execute() or OperationResult(True)
    if console is not None:
        section(console, "Result")
        status_line(console, "completed" if result.ok else "failed", result.message, state=RiskLevel.INFO if result.ok else RiskLevel.BLOCKING)
    return result
