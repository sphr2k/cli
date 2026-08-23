from __future__ import annotations

import asyncio
from collections.abc import Sequence

from sphr2k_cli.console import console
from sphr2k_cli.fuzzy_selector import (
    CompletionProbe,
    ProbeResult,
    ProbeState,
    RefreshMode,
    SelectionAction,
)

from .client import PodClient
from .model import Pod, PodDetails
from .session import PodSession


class DeletePodProbe:
    """Conforms to the ``CompletionProbe`` Protocol structurally (PEP 544); no base class."""

    def probe(self, current: Pod | None) -> ProbeResult:
        if current is None:
            return ProbeResult(ProbeState.SUCCEEDED, "pod deleted")
        return ProbeResult(ProbeState.PENDING)


class ShellAction(SelectionAction[Pod]):
    id = "shell"
    key = "enter"
    label = "Shell"
    refresh_mode = RefreshMode.NONE

    def __init__(self, session: PodSession) -> None:
        self.session = session

    async def execute(self, items: Sequence[Pod]) -> None:
        # Only shell into the first selected pod (like original kpodshell)
        pod = items[0]
        # For multi-container pods, use first container (like original does for single)
        # TODO: prompt container selection via second selector if needed
        container = pod.containers[0] if pod.containers else None
        await asyncio.to_thread(self.session.exec_shell, pod, container)


class LogsAction(SelectionAction[Pod]):
    id = "logs"
    key = "ctrl+l"
    label = "Logs"
    refresh_mode = RefreshMode.NONE

    def __init__(self, session: PodSession) -> None:
        self.session = session

    async def execute(self, items: Sequence[Pod]) -> None:
        pod = items[0]
        container = pod.containers[0] if pod.containers else None
        await asyncio.to_thread(self.session.logs, pod, container)


class DeleteAction(SelectionAction[Pod]):
    id = "delete"
    key = "ctrl+d"
    label = "Delete"
    refresh_mode = RefreshMode.ONCE

    def __init__(self, client: PodClient) -> None:
        self.client = client

    def confirmation(self, items: Sequence[Pod]) -> str:
        return f"Delete {len(items)} pod(s)?"

    async def execute(self, items: Sequence[Pod]) -> None:
        await asyncio.gather(*(asyncio.to_thread(self.client.delete_pod, pod) for pod in items))

    def completion_probe(self, item: Pod) -> CompletionProbe[Pod]:
        return DeletePodProbe()


def render_pod_details(details: PodDetails) -> None:
    """Render describe output (presentation boundary for TUI/CLI)."""
    console.print(f"[bold]Pod:[/bold] {details.namespace}/{details.name}")
    console.print(f"  Node:    {details.node or '-'}")
    console.print(f"  Pod IP:  {details.pod_ip or '-'}")
    console.print(f"  Phase:   {details.phase}")
    console.print(f"  Labels:  {details.labels}")
    console.print("[bold]Containers:[/bold]")
    for c in details.containers:
        console.print(f"  - {c.name}  image={c.image}")
        console.print(f"      ready={c.ready} restarts={c.restarts}")
        if c.state is not None:
            console.print(f"      state={c.state}")
    if details.events:
        console.print("[bold]Events:[/bold]")
        for ev in details.events:
            console.print(f"  {ev.timestamp}  {ev.type}  {ev.reason}: {ev.message}")


class DescribeAction(SelectionAction[Pod]):
    id = "describe"
    key = "ctrl+i"
    label = "Describe"
    refresh_mode = RefreshMode.NONE

    def __init__(self, client: PodClient) -> None:
        self.client = client

    async def execute(self, items: Sequence[Pod]) -> None:
        pod = items[0]
        details = await asyncio.to_thread(self.client.describe, pod)
        render_pod_details(details)
