from __future__ import annotations

import datetime
from collections.abc import Mapping, Sequence
from typing import cast

from .model import ContainerDetail, Pod, PodDetails, PodEvent

type JsonObject = Mapping[str, object]


def _object(value: object) -> JsonObject:
    return cast(JsonObject, value) if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[object]:
    return cast(Sequence[object], value) if isinstance(value, (list, tuple)) else ()


def _string(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def _int(value: object, default: int = 0) -> int:
    return value if isinstance(value, int) else default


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


def _summarize_state(state: JsonObject) -> str | None:
    if not state:
        return None
    for key in ("running", "waiting", "terminated"):
        sub = _object(state.get(key))
        if not sub:
            continue
        if key == "running":
            started = _string(sub.get("startedAt"))
            detail = f" since {started}" if started else ""
        elif key == "waiting":
            detail = f" ({_string(sub.get('reason'))})"
        else:
            exit_code = sub.get("exitCode")
            code = str(exit_code) if exit_code is not None else "?"
            detail = f" (exit {code}, {_string(sub.get('reason'))})"
        return f"{key}{detail}"
    return "unknown"


def parse_pod_details(pod: JsonObject, events: Sequence[JsonObject]) -> PodDetails:
    metadata = _object(pod.get("metadata"))
    spec = _object(pod.get("spec"))
    status = _object(pod.get("status"))

    labels = {str(k): str(v) for k, v in _object(metadata.get("labels")).items()}

    statuses = {
        _string(_object(cs).get("name")): _object(cs)
        for cs in _sequence(status.get("containerStatuses"))
    }
    containers: list[ContainerDetail] = []
    for c in _sequence(spec.get("containers")):
        cobj = _object(c)
        cname = _string(cobj.get("name"))
        if not cname:
            continue
        cs = statuses.get(cname, {})
        containers.append(
            ContainerDetail(
                name=cname,
                image=_string(cobj.get("image"), "-"),
                ready=cs.get("ready") is True,
                restarts=_int(cs.get("restartCount")),
                state=_summarize_state(_object(cs.get("state"))),
            )
        )

    pod_events = tuple(
        PodEvent(
            timestamp=_string(ev.get("lastTimestamp")) or _string(ev.get("eventTime")),
            type=_string(ev.get("type")),
            reason=_string(ev.get("reason")),
            message=_string(ev.get("message")),
        )
        for ev in events
    )

    return PodDetails(
        namespace=_string(metadata.get("namespace")),
        name=_string(metadata.get("name")),
        node=_string(spec.get("nodeName")),
        pod_ip=_string(status.get("podIP")),
        phase=_string(status.get("phase"), "Unknown"),
        labels=labels,
        containers=tuple(containers),
        events=pod_events,
    )
