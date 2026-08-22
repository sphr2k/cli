from __future__ import annotations

import logging
from typing import NoReturn

from rich.console import Console
from rich.logging import RichHandler

console = Console()
err_console = Console(stderr=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    datefmt="[%X]",
    handlers=[RichHandler(console=console, rich_tracebacks=True)],
)
log = logging.getLogger("sphr2k")


def die(msg: str, code: int = 1) -> NoReturn:
    err_console.print(f"[red]Error:[/red] {msg}")
    raise SystemExit(code)
