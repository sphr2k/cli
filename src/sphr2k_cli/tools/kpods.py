# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
from __future__ import annotations

import sys
from typing import Annotated

from cyclopts import App, Parameter
from kubernetes.client.exceptions import ApiException

from sphr2k_cli.cli_helpers import (
    confirm_many as _confirm_many,
)
from sphr2k_cli.cli_helpers import (
    format_api_error as _format_api_error,
)
from sphr2k_cli.cli_helpers import handle_results as _handle_results
from sphr2k_cli.cli_helpers import print_dry_run as _print_dry_run
from sphr2k_cli.console import console, die, err_console
from sphr2k_cli.k8s_pods import run_pods_tui
from sphr2k_cli.k8s_pods.client import K8sPodsClient
from sphr2k_cli.k8s_pods.model import Pod

app = App(name="kpods", help="Kubernetes pod helper - fuzzy selector for pods")


def tui(namespace: str | None = None) -> None:
    """Open the interactive pod selector."""
    if not sys.stdout.isatty():
        die("interactive mode requires a TTY; pass a workload or use a subcommand")
    run_pods_tui(K8sPodsClient(), namespace)


app.default_command = tui


def _resolve(
    client: K8sPodsClient, workload: str, namespace: str | None, *, yes: bool = False
) -> tuple[Pod, ...]:
    from sphr2k_cli.fuzzy_selector import select_many

    pods = client.list_pods(namespace)
    if workload:
        needle = workload.casefold()
        matched = [
            p for p in pods if needle in p.key.casefold() or needle in p.search_text.casefold()
        ]
        if not matched:
            die("no pods match that workload" if workload else "no pods found")
        return tuple(matched)
    # workload == "" -> interactive selector or bulk with --yes
    if not pods:
        die("no pods found")
    if yes:
        return tuple(pods)
    if not sys.stdin.isatty() or not sys.stdout.isatty():
        die(
            "interactive selection requires a TTY; pass a WORKLOAD or use --yes to act on all "
            f"{len(pods)} matched pod(s)"
        )
    return select_many(
        pods,
        title="Select pods",
        key=lambda pod: pod.key,
        label=lambda pod: pod.key,
        search_text=lambda pod: pod.search_text,
    )


@app.command
def logs(
    workload: str = "",
    namespace: str | None = None,
    yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False,  # kept for compat, unused
    dry_run: bool = False,
) -> None:
    """Tail logs for matched pods.

    Use --dry-run to show planned targets. Logs is read-only so no confirmation
    is required even for multi-target matches.
    """
    _ = yes  # suppress unused warning, kept for CLI compat
    client = K8sPodsClient()
    targets = _resolve(client, workload, namespace, yes=yes)
    if not targets:
        die("no pods selected")
    operation = "logs"
    if dry_run:
        _print_dry_run(targets, operation, item_label="pod(s)")
        return
    # L7: read-only, no confirmation required. H2: multi-pod must not follow forever.
    failures: list[tuple[Pod, Exception]] = []
    successes: list[Pod] = []
    follow = len(targets) == 1
    for pod in targets:
        try:
            if len(targets) > 1:
                console.print(f"[bold]--- logs for {pod.key} ---[/bold]")
            else:
                console.print(f"Tailing logs for {pod.key} ...")
            client.logs(pod, follow=follow)
            successes.append(pod)
        except KeyboardInterrupt:
            err_console.print(f"[yellow]Logs for {pod.key} interrupted by user[/yellow]")
            raise SystemExit(130) from None
        except ApiException as exc:
            msg = _format_api_error(exc)
            err_console.print(f"[red]Failed {operation} for {pod.key}: {msg}[/red]")
            err_console.print(
                "  Hint: check kube context ($KUBE_CONTEXT), namespace, and permissions."
            )
            failures.append((pod, exc))
        except Exception as exc:
            err_console.print(f"[red]Failed {operation} for {pod.key}: {exc}[/red]")
            failures.append((pod, exc))
    _handle_results(successes, failures, operation)


@app.command
def delete(
    workload: str = "",
    namespace: str | None = None,
    yes: Annotated[bool, Parameter(name=["--yes", "-y"])] = False,
    dry_run: bool = False,
) -> None:
    """Delete matched pods.

    Use --yes to skip confirmation for multi-target matches, --dry-run to show planned targets.
    """
    client = K8sPodsClient()
    targets = _resolve(client, workload, namespace, yes=yes)
    if not targets:
        die("no pods selected")
    operation = "delete"
    if dry_run:
        _print_dry_run(targets, operation, item_label="pod(s)")
        return
    # M5: destructive delete requires --yes when not TTY, even for single target.
    if not yes and not sys.stdout.isatty():
        die("refusing to delete without --yes in non-interactive mode")
    if len(targets) > 1:
        _confirm_many([t.key for t in targets], operation, yes)
    failures: list[tuple[Pod, Exception]] = []
    successes: list[Pod] = []
    for pod in targets:
        try:
            console.print(f"Deleting {pod.key} ...")
            client.delete_pod(pod)
            successes.append(pod)
        except ApiException as exc:
            msg = _format_api_error(exc)
            err_console.print(f"[red]Failed {operation} for {pod.key}: {msg}[/red]")
            err_console.print(
                "  Hint: check kube context ($KUBE_CONTEXT), namespace, and permissions."
            )
            failures.append((pod, exc))
        except Exception as exc:
            err_console.print(f"[red]Failed {operation} for {pod.key}: {exc}[/red]")
            failures.append((pod, exc))
    _handle_results(successes, failures, operation)
