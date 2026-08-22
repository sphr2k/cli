# pyright: reportUnknownArgumentType=false, reportUnknownLambdaType=false, reportUnknownMemberType=false, reportUnknownVariableType=false
from __future__ import annotations

import sys

from cyclopts import App

from sphr2k_cli.console import console, die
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


def _resolve(client: K8sPodsClient, workload: str, namespace: str | None) -> tuple[Pod, ...]:
    from sphr2k_cli.fuzzy_selector import select_many

    pods = client.list_pods(namespace)
    if not workload:
        return tuple(pods)
    needle = workload.casefold()
    matched = [p for p in pods if needle in p.key.casefold() or needle in p.search_text.casefold()]
    if not matched:
        die("no pods match that workload" if workload else "no pods found")
    if workload:
        return tuple(matched)
    return select_many(
        matched,
        title="Select pods",
        key=lambda pod: pod.key,
        label=lambda pod: pod.key,
        search_text=lambda pod: pod.search_text,
    )


@app.command
def logs(workload: str = "", namespace: str | None = None) -> None:
    """Tail logs for matched pods."""
    client = K8sPodsClient()
    for pod in _resolve(client, workload, namespace):
        console.print(f"Tailing logs for {pod.key} ...")
        client.logs(pod)


@app.command
def delete(workload: str = "", namespace: str | None = None) -> None:
    """Delete matched pods."""
    client = K8sPodsClient()
    for pod in _resolve(client, workload, namespace):
        console.print(f"Deleting {pod.key} ...")
        client.delete_pod(pod)
