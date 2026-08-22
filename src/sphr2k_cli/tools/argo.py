import sys

from cyclopts import App

from sphr2k_cli.console import console, die
from sphr2k_cli.fzf import select_multi
from sphr2k_cli.kube import K8s
from sphr2k_cli.tui import run_tui

app = App(name="argo", help="Argo CD helper CLI")


def tui() -> None:
    """Interactive table (rich + ctrl-keys). Requires a TTY."""
    if not sys.stdout.isatty():
        die("interactive mode requires a TTY; pass a WORKLOAD or use a subcommand")
    k = K8s()
    run_tui(k)


app.default_command = tui


def match_apps(apps: list[dict], workload: str) -> list[dict]:
    if not workload:
        return apps
    wl = workload.lower()
    return [a for a in apps if wl in f"{a['namespace']}/{a['name']}".lower()]


def _resolve(k: K8s, workload: str) -> list[dict]:
    apps = k.list_applications()
    matched = match_apps(apps, workload)
    if not matched:
        die("no applications match that workload" if workload else "no applications found")
    if workload:
        return matched
    return select_multi(
        matched,
        prompt="argo> ",
        header="Select applications",
        fmt=lambda a: f"{a['namespace']}/{a['name']}",
    )


@app.command
def sync(workload: str = "", force: bool = False) -> None:
    """Hard refresh + sync matched applications."""
    k = K8s()
    for a in _resolve(k, workload):
        console.print(f"Refreshing and syncing {a['namespace']}/{a['name']} ...")
        k.sync(a, force=force)


@app.command
def disable_sync(workload: str = "") -> None:
    """Disable automated sync for matched applications."""
    k = K8s()
    for a in _resolve(k, workload):
        console.print(f"Disabling autosync for {a['namespace']}/{a['name']} ...")
        k.disable_autosync(a)


@app.command
def enable_sync(workload: str = "") -> None:
    """Enable automated sync for matched applications."""
    k = K8s()
    for a in _resolve(k, workload):
        console.print(f"Enabling autosync for {a['namespace']}/{a['name']} ...")
        k.enable_autosync(a)


@app.command
def scale(action: str) -> None:
    """Scale Argo CD reconcilers: up | down | status."""
    k = K8s()
    if action == "status":
        pods = k.reconciler_pod_names()
        console.print("[bold]application-controller[/bold] (sts)")
        for p in pods["application-controller"]:
            console.print(f"  {p}")
        console.print("[bold]applicationset-controller[/bold] (deploy)")
        for p in pods["applicationset-controller"]:
            console.print(f"  {p}")
        return
    if action not in ("up", "down"):
        die("action must be up | down | status")
    replicas = 1 if action == "up" else 0
    k.scale_reconcilers(replicas)
    console.print(f"Scaled Argo CD reconcilers to {replicas}")
