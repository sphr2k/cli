# pyright: reportUnknownArgumentType=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportMissingParameterType=false
from __future__ import annotations

import asyncio
import subprocess
from collections.abc import Sequence

from sphr2k_cli.fuzzy_selector import CompletionProbe, RefreshMode, SelectionAction

from .client import K8sPodsClient
from .model import Pod


class DeletePodProbe(CompletionProbe[Pod]):
    def complete(self, current: Pod | None) -> bool:
        # Pod gone -> done
        return current is None


class ShellAction(SelectionAction[Pod]):
    id = "shell"
    key = "enter"
    label = "Shell"
    refresh_mode = RefreshMode.NONE

    def __init__(self, client: K8sPodsClient) -> None:
        self.client = client

    async def execute(self, items: Sequence[Pod]) -> None:
        # Only shell into the first selected pod (like original kpodshell)
        pod = items[0]
        # For multi-container pods, use first container (like original does for single)
        # TODO: prompt container selection via second selector if needed
        container = pod.containers[0] if pod.containers else None
        await asyncio.to_thread(self.client.exec_shell, pod, container)


class LogsAction(SelectionAction[Pod]):
    id = "logs"
    key = "ctrl+l"
    label = "Logs"
    refresh_mode = RefreshMode.NONE

    def __init__(self, client: K8sPodsClient) -> None:
        self.client = client

    async def execute(self, items: Sequence[Pod]) -> None:
        pod = items[0]
        container = pod.containers[0] if pod.containers else None
        await asyncio.to_thread(self.client.logs, pod, container)


class DeleteAction(SelectionAction[Pod]):
    id = "delete"
    key = "ctrl+d"
    label = "Delete"
    refresh_mode = RefreshMode.ONCE

    def __init__(self, client: K8sPodsClient) -> None:
        self.client = client

    def confirmation(self, items: Sequence[Pod]) -> str:
        return f"Delete {len(items)} pod(s)?"

    async def execute(self, items: Sequence[Pod]) -> None:
        await asyncio.gather(*(asyncio.to_thread(self.client.delete_pod, pod) for pod in items))

    def completion_probe(self, item: Pod) -> CompletionProbe[Pod]:
        return DeletePodProbe()


class DescribeAction(SelectionAction[Pod]):
    id = "describe"
    key = "ctrl+i"
    label = "Describe"
    refresh_mode = RefreshMode.NONE

    def __init__(self, client: K8sPodsClient) -> None:
        self.client = client

    async def execute(self, items: Sequence[Pod]) -> None:
        pod = items[0]
        subprocess.run(["kubectl", "describe", "pod", "-n", pod.namespace, pod.name])
