# pyright: reportUnknownMemberType=false, reportUnknownArgumentType=false
from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Annotated

from cyclopts import App, Parameter
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.argo import ArgoApplication, ArgoClient, run_argo_tui
from sphr2k_cli.cli_helpers import confirm_many as _confirm_many
from sphr2k_cli.cli_helpers import format_api_error as _format_api_error
from sphr2k_cli.cli_helpers import handle_results as _handle_results
from sphr2k_cli.cli_helpers import print_dry_run as _print_dry_run
from sphr2k_cli.console import console, die, err_console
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


def _resolve(
    client: ArgoClient, workload: str, *, yes: bool = False
) -> tuple[ArgoApplication, ...]:
    apps = client.list_applications()
    matched = match_apps(apps, workload)
    if not matched:
        die("no applications match that workload" if workload else "no applications found")
    if workload:
        return tuple(matched)
    # workload == "" -> interactive selector or bulk with --yes
    if yes:
        return tuple(matched)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        die(
            "interactive selection requires a TTY; pass a WORKLOAD or use --yes to act on all "
            f"{len(matched)} matched application(s)"
        )
    return select_many(
        matched,
        title="Select applications",
        key=lambda application: application.key,
        label=lambda application: application.key,
        search_text=lambda application: application.search_text,
    )


def _confirm_scale_down(yes: bool) -> None:
    if yes:
        return
    targets = [
        "argocd/argocd-application-controller (sts)",
        "argocd/argocd-applicationset-controller (deploy)",
    ]
    err_console.print("[yellow]Scale down will set replicas=0 for:[/yellow]")
    for t in targets:
        err_console.print(f"  - {t}")
    if not sys.stdout.isatty():
        die("refusing to scale down without --yes in non-interactive mode")
    err_console.print("Proceed with scale down (replicas 0)? [y/N]: ", end="")
    try:
        try:
            answer = input().strip().lower()  # type: ignore[call-arg]
        except TypeError:
            answer = input("").strip().lower()  # type: ignore[call-arg]
    except EOFError:
        die("scale down cancelled (no input)")
    if answer not in ("y", "yes"):
        die("scale down cancelled")


@app.command
def sync(
    workload: str = "",
    force: bool = False,
    yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False,
    dry_run: bool = False,
) -> None:
    """Hard refresh and sync matched applications.

    WORKLOAD is a case-insensitive substring of namespace/name. Use --yes to skip
    confirmation for multi-target matches, --dry-run to show planned targets.
    """
    client = ArgoClient()
    targets = _resolve(client, workload, yes=yes)
    if not targets:
        die("no applications selected")
    operation = "force sync" if force else "sync"
    if dry_run:
        _print_dry_run(targets, operation, item_label="application(s)")
        return
    # H3: unify confirmation for interactive multi-select - always confirm when >1
    if len(targets) > 1:
        _confirm_many([t.key for t in targets], operation, yes)
    failures: list[tuple[ArgoApplication, Exception]] = []
    successes: list[ArgoApplication] = []
    for application in targets:
        try:
            console.print(f"Refreshing and syncing {application.key} ...")
            client.sync(application, force=force)
            successes.append(application)
        except ApiException as exc:
            msg = _format_api_error(exc)
            err_console.print(f"[red]Failed {operation} for {application.key}: {msg}[/red]")
            err_console.print(
                "  Hint: check kube context ($KUBE_CONTEXT), permissions, and Argo CD health."
            )
            failures.append((application, exc))
        except Exception as exc:
            err_console.print(f"[red]Failed {operation} for {application.key}: {exc}[/red]")
            err_console.print("  Hint: check kube context and connectivity.")
            failures.append((application, exc))
    _handle_results(successes, failures, operation)


@app.command
def disable_sync(
    workload: str = "",
    yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False,
    dry_run: bool = False,
) -> None:
    """Disable automated sync for matched applications.

    Use --yes to skip confirmation for multi-target matches, --dry-run to show planned targets.
    """
    client = ArgoClient()
    targets = _resolve(client, workload, yes=yes)
    if not targets:
        die("no applications selected")
    operation = "disable-sync"
    if dry_run:
        _print_dry_run(targets, operation, item_label="application(s)")
        return
    if len(targets) > 1:
        _confirm_many([t.key for t in targets], operation, yes)
    failures: list[tuple[ArgoApplication, Exception]] = []
    successes: list[ArgoApplication] = []
    for application in targets:
        try:
            console.print(f"Disabling autosync for {application.key} ...")
            client.disable_autosync(application)
            successes.append(application)
        except ApiException as exc:
            msg = _format_api_error(exc)
            err_console.print(f"[red]Failed {operation} for {application.key}: {msg}[/red]")
            err_console.print("  Hint: check kube context ($KUBE_CONTEXT) and permissions.")
            failures.append((application, exc))
        except Exception as exc:
            err_console.print(f"[red]Failed {operation} for {application.key}: {exc}[/red]")
            failures.append((application, exc))
    _handle_results(successes, failures, operation)


@app.command
def enable_sync(
    workload: str = "",
    yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False,
    dry_run: bool = False,
) -> None:
    """Enable automated sync for matched applications.

    Use --yes to skip confirmation for multi-target matches, --dry-run to show planned targets.
    """
    client = ArgoClient()
    targets = _resolve(client, workload, yes=yes)
    if not targets:
        die("no applications selected")
    operation = "enable-sync"
    if dry_run:
        _print_dry_run(targets, operation, item_label="application(s)")
        return
    if len(targets) > 1:
        _confirm_many([t.key for t in targets], operation, yes)
    failures: list[tuple[ArgoApplication, Exception]] = []
    successes: list[ArgoApplication] = []
    for application in targets:
        try:
            console.print(f"Enabling autosync for {application.key} ...")
            client.enable_autosync(application)
            successes.append(application)
        except ApiException as exc:
            msg = _format_api_error(exc)
            err_console.print(f"[red]Failed {operation} for {application.key}: {msg}[/red]")
            err_console.print("  Hint: check kube context ($KUBE_CONTEXT) and permissions.")
            failures.append((application, exc))
        except Exception as exc:
            err_console.print(f"[red]Failed {operation} for {application.key}: {exc}[/red]")
            failures.append((application, exc))
    _handle_results(successes, failures, operation)


@app.command
def scale(
    action: str,
    yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False,
    dry_run: bool = False,
) -> None:
    """Scale Argo CD reconcilers: up | down | status.

    Use --yes to skip confirmation for scale down, --dry-run to show planned action.
    """
    client = ArgoClient()
    match action:
        case "status":
            if dry_run:
                err_console.print(
                    "[dim]dry-run: status is read-only, no changes would be made[/dim]"
                )
            pods = client.reconciler_pod_names()
            console.print("[bold]application-controller[/bold] (sts)")
            for pod in pods["application-controller"]:
                console.print(f"  {pod}")
            console.print("[bold]applicationset-controller[/bold] (deploy)")
            for pod in pods["applicationset-controller"]:
                console.print(f"  {pod}")
        case "up" | "down":
            replicas = 1 if action == "up" else 0
            operation = f"scale {action}"
            if dry_run:
                console.print(f"[bold]Dry run:[/bold] would {operation} reconcilers to {replicas}:")
                console.print("  - argocd/argocd-application-controller (sts)")
                console.print("  - argocd/argocd-applicationset-controller (deploy)")
                return
            if action == "down":
                _confirm_scale_down(yes)
            # also apply generic TTY check for up with --dry-run already handled
            try:
                client.scale_reconcilers(replicas)
            except ApiException as exc:
                msg = _format_api_error(exc)
                err_console.print(f"[red]Failed {operation}: {msg}[/red]")
                err_console.print("  Hint: check kube context ($KUBE_CONTEXT) and permissions.")
                raise SystemExit(1) from exc
            except Exception as exc:
                err_console.print(f"[red]Failed {operation}: {exc}[/red]")
                raise SystemExit(1) from exc
            console.print(f"Scaled Argo CD reconcilers to {replicas}")
        case _:
            die("action must be up | down | status")
