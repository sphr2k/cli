# pyright: reportUnknownMemberType=false, reportUnknownArgumentType=false, reportUnknownVariableType=false
from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Any, TypeVar

from kubernetes.client.exceptions import ApiException

from sphr2k_cli.console import console, die, err_console

T = TypeVar("T")


def format_api_error(exc: ApiException) -> str:
    parts: list[str] = []
    if exc.status is not None:
        parts.append(f"status={exc.status}")
    if exc.reason:
        parts.append(f"reason={exc.reason}")
    body = getattr(exc, "body", None)
    if body:
        body_str = str(body).strip()
        if len(body_str) > 500:
            body_str = body_str[:500] + "..."
        parts.append(f"body={body_str}")
    return ", ".join(parts) if parts else str(exc)


def confirm_many(keys: Sequence[str], operation: str, yes: bool) -> None:
    """Confirm bulk operation when >1 targets.

    Prints matched keys to err_console. If ``yes`` is True, skips.
    If stdout is not a TTY, dies unless ``yes``. Otherwise prompts on
    err_console (L8) and reads answer from stdin via ``input()`` so
    tests can monkeypatch ``builtins.input``.

    The prompt is written to stderr (err_console) instead of stdout.
    """
    if yes:
        return
    count = len(keys)
    if count <= 1:
        return
    err_console.print(f"[yellow]Matched {count} item(s) for {operation}:[/yellow]")
    for k in keys:
        err_console.print(f"  - {k}")
    if not sys.stdout.isatty():
        die(f"refusing to act on {count} items without --yes in non-interactive mode")
    # Prompt to stderr, read from stdin without duplicating prompt on stdout.
    err_console.print(f"Proceed with {operation} on {count} item(s)? [y/N]: ", end="")
    try:
        # Support both real input() and test mocks that expect an arg.
        try:
            answer = input().strip().lower()  # type: ignore[call-arg]
        except TypeError:
            answer = input("").strip().lower()  # type: ignore[call-arg]
    except EOFError:
        die(f"{operation} cancelled (no input)")
    if answer not in ("y", "yes"):
        die(f"{operation} cancelled")


def print_dry_run(targets: Sequence[Any], operation: str, *, item_label: str = "item(s)") -> None:
    """Generic dry-run printer. Targets must have ``.key`` attribute."""
    console.print(f"[bold]Dry run:[/bold] would {operation} {len(targets)} {item_label}:")
    for t in targets:
        key = getattr(t, "key", str(t))
        console.print(f"  - {key}")


def handle_results[T](
    successes: Sequence[T],
    failures: Sequence[tuple[T, Exception]],
    operation: str,
) -> None:
    """Generic result handler: partial/all failures exit 1, all success prints green."""
    if failures and not successes:
        err_console.print(
            f"[red]Operation '{operation}' failed for all {len(failures)} item(s).[/red]"
        )
        for item, exc in failures:
            key = getattr(item, "key", str(item))
            err_console.print(f"  - {key}: {exc}")
        raise SystemExit(1)
    if failures and successes:
        err_console.print(
            f"[yellow]Partial success for '{operation}': {len(successes)} succeeded, "
            f"{len(failures)} failed.[/yellow]"
        )
        if successes:
            err_console.print("  Succeeded:")
            for item in successes:
                key = getattr(item, "key", str(item))
                err_console.print(f"    - {key}")
        err_console.print("  Failed:")
        for item, exc in failures:
            key = getattr(item, "key", str(item))
            err_console.print(f"    - {key}: {exc}")
        raise SystemExit(1)
    # all succeeded
    console.print(f"[green]Success: {operation} completed for {len(successes)} item(s).[/green]")
