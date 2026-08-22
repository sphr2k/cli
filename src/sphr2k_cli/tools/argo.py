from __future__ import annotations

import sys
from collections.abc import Sequence

from cyclopts import App

from sphr2k_cli.argo import ArgoApplication, ArgoClient, run_argo_tui
from sphr2k_cli.console import console, die
from sphr2k_cli.fuzzy_selector import select_many

app = App(name="argo", help="Argo CD helper CLI")


def tui() -> None:
    """Open the interactive Argo application selector."""
    if not sys.stdout.isatty():
        die("interactive mode requires a TTY; pass a WORKLOAD or use a subcommand")
    run_argo_tui(ArgoClient())


app.default_command = tui


def match_apps(
    apps: Sequence[ArgoApplication],
    workload: str,
) -> list[ArgoApplication]:
    if not workload:
        return list(apps)
    needle = workload.casefold()
    return [app for app in apps if needle in app.key.casefold()]


def _resolve(client: ArgoClient, workload: str) -> tuple[ArgoApplication, ...]:
    apps = client.list_applications()
    matched = match_apps(apps, workload)
    if not matched:
        die("no applications match that workload" if workload else "no applications found")
    if workload:
        return tuple(matched)
    return select_many(
        matched,
        title="Select applications",
        key=lambda application: application.key,
        label=lambda application: application.key,
        search_text=lambda application: application.search_text,
    )


@app.command
def sync(workload: str = "", force: bool = False) -> None:
    """Hard refresh and sync matched applications."""
    client = ArgoClient()
    for application in _resolve(client, workload):
        console.print(f"Refreshing and syncing {application.key} ...")
        client.sync(application, force=force)


@app.command
def disable_sync(workload: str = "") -> None:
    """Disable automated sync for matched applications."""
    client = ArgoClient()
    for application in _resolve(client, workload):
        console.print(f"Disabling autosync for {application.key} ...")
        client.disable_autosync(application)


@app.command
def enable_sync(workload: str = "") -> None:
    """Enable automated sync for matched applications."""
    client = ArgoClient()
    for application in _resolve(client, workload):
        console.print(f"Enabling autosync for {application.key} ...")
        client.enable_autosync(application)


@app.command
def scale(action: str) -> None:
    """Scale Argo CD reconcilers: up | down | status."""
    client = ArgoClient()
    match action:
        case "status":
            pods = client.reconciler_pod_names()
            console.print("[bold]application-controller[/bold] (sts)")
            for pod in pods["application-controller"]:
                console.print(f"  {pod}")
            console.print("[bold]applicationset-controller[/bold] (deploy)")
            for pod in pods["applicationset-controller"]:
                console.print(f"  {pod}")
        case "up" | "down":
            replicas = 1 if action == "up" else 0
            client.scale_reconcilers(replicas)
            console.print(f"Scaled Argo CD reconcilers to {replicas}")
        case _:
            die("action must be up | down | status")
