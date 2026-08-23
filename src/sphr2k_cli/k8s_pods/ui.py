from __future__ import annotations

import os

from sphr2k_cli.console import die
from sphr2k_cli.fuzzy_selector import (
    AcceptBinding,
    Column,
    FuzzySelectorApp,
    PollingConfig,
    SelectorConfig,
)

from .actions import DeleteAction, DescribeAction, LogsAction
from .client import PodClient
from .model import NoViableShellError, Pod
from .session import PodSession
from .source import PodsSource


def _phase_style(item: Pod) -> str | None:
    return {
        "Running": "green",
        "Pending": "yellow",
        "Succeeded": "green",
        "Failed": "red",
        "Unknown": "dim",
    }.get(item.phase)


def _ready_style(item: Pod) -> str | None:
    # ready like "1/1" -> green if all ready, yellow otherwise
    try:
        ready, total = item.ready.split("/")
        if ready == total:
            return "green"
        return "yellow"
    except Exception:
        return None


def create_pods_selector(
    client: PodClient, session: PodSession, namespace: str | None = None
) -> SelectorConfig[Pod, str]:
    return SelectorConfig(
        title="kpods",
        subtitle=namespace or os.environ.get("KUBE_CONTEXT", "default"),
        source=PodsSource(client, namespace),
        key=lambda item: item.key,
        search_text=lambda item: item.search_text,
        copy_text=lambda item: item.name,
        columns=(
            Column(key="namespace", title="NAMESPACE", render=lambda item: item.namespace),
            Column(key="name", title="NAME", render=lambda item: item.name),
            Column(key="phase", title="PHASE", render=lambda item: item.phase, style=_phase_style),
            Column(key="ready", title="READY", render=lambda item: item.ready, style=_ready_style),
            Column(key="restarts", title="RESTARTS", render=lambda item: str(item.restarts)),
            Column(key="age", title="AGE", render=lambda item: item.age),
            Column(key="node", title="NODE", render=lambda item: item.node),
            Column(
                key="containers",
                title="CONTAINERS",
                render=lambda item: ",".join(item.containers),
                style=lambda _item: "dim",
            ),
        ),
        actions=(
            LogsAction(session),
            DescribeAction(client),
            DeleteAction(client),
        ),
        accept=AcceptBinding(key="enter", label="Shell"),
        multi_select=False,
        polling=PollingConfig(interval_seconds=1.0, timeout_seconds=30.0),
    )


def run_pods_tui(client: PodClient, session: PodSession, namespace: str | None = None) -> None:
    result = FuzzySelectorApp(create_pods_selector(client, session, namespace)).run()
    if result:
        pod = result[0]
        # handle container selection for multi-container pods
        container: str | None = pod.containers[0] if pod.containers else None
        if len(pod.containers) > 1:
            # for now pick first; could use second selector if needed
            # to keep it simple and match original kpodshell's fzf for containers,
            # we default to first - the shell probe will try bash/sh
            pass
        try:
            session.exec_shell(pod, container)
        except NoViableShellError as error:
            die(str(error))
