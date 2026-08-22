import shutil

from .console import die


def require_commands(*names: str) -> None:
    missing = [n for n in names if shutil.which(n) is None]
    if missing:
        die(f"missing required command(s): {', '.join(missing)}")
