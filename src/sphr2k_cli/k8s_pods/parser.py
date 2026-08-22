from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
from typing import cast

from .model import Pod

type JsonObject = Mapping[str, object]


def _object(value: object) -> JsonObject:
    return cast(JsonObject, value) if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[object]:
    return cast(Sequence[object], value) if isinstance(value, (list, tuple)) else ()


def _string(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _age(created: str) -> str:
    if not created:
        return "-"
    try:
        dt = datetime.datetime.fromisoformat(created.replace("Z", "+00:00"))
        delta = datetime.datetime.now(datetime.UTC) - dt
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return f"{seconds}s"
        if seconds < 3600:
            return f"{seconds // 60}m"
        if seconds < 86400:
            return f"{seconds // 3600}h"
        return f"{seconds // 86400}d"
    except Exception:
        return "-"


def format_age(created: str) -> str:
    return _age(created)


def parse_pod(item: JsonObject) -> Pod:
    metadata = _object(item.get("metadata"))
    spec = _object(item.get("spec"))
    status = _object(item.get("status"))

    namespace = _string(metadata.get("namespace"), "default")
    name = _string(metadata.get("name"))
    phase = _string(status.get("phase"), "Unknown")
    node = _string(spec.get("nodeName")) or _string(status.get("hostIP"))

    # containers
    containers_spec = _sequence(spec.get("containers"))
    containers = tuple(
        _string(_object(c).get("name")) for c in containers_spec if _string(_object(c).get("name"))
    )

    # ready / restarts from containerStatuses
    statuses = _sequence(status.get("containerStatuses"))
    ready_count = 0
    restarts = 0
    for cs in statuses:
        obj = _object(cs)
        if obj.get("ready") is True:
            ready_count += 1
        raw_restart = obj.get("restartCount")
        if isinstance(raw_restart, int):
            restarts += raw_restart
        elif isinstance(raw_restart, str) and raw_restart.isdigit():
            restarts += int(raw_restart)
    total = len(containers) if containers else len(statuses)
    ready = f"{ready_count}/{total}" if total else "0/0"

    # age from creationTimestamp
    created = _string(metadata.get("creationTimestamp"))
    age = _age(created)

    return Pod(
        namespace=namespace,
        name=name,
        phase=phase,
        ready=ready,
        restarts=restarts,
        age=age,
        node=node,
        containers=containers,
    )


def parse_pod_list(document: JsonObject) -> list[Pod]:
    return [parse_pod(_object(item)) for item in _sequence(document.get("items"))]
