"""Presentation formatting for the selector TUI (help text and status line).

Pure functions of the config/state so they can be unit-tested without a running
Textual app. The app owns the widgets and timers; these functions only compute
the strings to display.
"""

from __future__ import annotations

from collections.abc import Hashable, Sequence

from ..model import SelectionAction, SelectorConfig


def help_lines[T, K: Hashable](
    config: SelectorConfig[T, K],
    actions: Sequence[SelectionAction[T]],
) -> tuple[str, ...]:
    """Build the help screen lines from the config and registered actions."""
    lines = [config.title, ""]
    lines.extend(f"{action.key:<12} {action.label}" for action in actions)
    if config.accept is not None:
        lines.append(f"{config.accept.key:<12} {config.accept.label}")
    if config.multi_select:
        lines.append(f"{config.bindings.toggle_mark:<12} Mark row")
    if config.bindings.copy is not None:
        lines.append(f"{config.bindings.copy:<12} Copy selected")
    lines.extend(
        (
            "Type         fuzzy filter",
            f"{config.bindings.backspace:<12} Delete filter character",
            f"{config.bindings.clear_filter:<12} Clear filter",
            f"{config.bindings.help:<12} Help",
            f"{' / '.join(config.bindings.quit):<12} Quit",
            "",
            "Click a column header to sort.",
        )
    )
    lines.extend(config.help_lines)
    return tuple(lines)


def status_text(busy: bool, spin_index: int, spinner: Sequence[str], status: str) -> str:
    """Compose the status line: a spinner glyph while busy, else a space."""
    glyph = spinner[spin_index] if busy else " "
    return f"{glyph} {status}"
