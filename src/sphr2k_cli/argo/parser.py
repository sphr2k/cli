from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import cast

from .model import ArgoApplication

type JsonObject = Mapping[str, object]


def _object(value: object) -> JsonObject:
    return cast(JsonObject, value) if isinstance(value, Mapping) else {}


def _sequence(value: object) -> Sequence[object]:
    return cast(Sequence[object], value) if isinstance(value, (list, tuple)) else ()


def _string(value: object, default: str = "") -> str:
    return value if isinstance(value, str) else default


def parse_application(item: JsonObject) -> ArgoApplication:
    metadata = _object(item.get("metadata"))
    spec = _object(item.get("spec"))
    status = _object(item.get("status"))
    sync_policy = _object(spec.get("syncPolicy"))
    automated_value = sync_policy.get("automated")
    automated = _object(automated_value)
    autosync_enabled = bool(
        automated_value is not None and automated.get("enabled") is not False
    )

    health = _object(status.get("health"))
    sync = _object(status.get("sync"))
    operation_state = _object(status.get("operationState"))
    operation = _string(operation_state.get("phase")) or None
    sync_status = _string(sync.get("status"), "Unknown")
    health_status = _string(health.get("status"), "Unknown")

    history = _sequence(status.get("history"))
    first_history: JsonObject = _object(history[0]) if history else {}
    history_revision = _string(first_history.get("revision"))
    comment = f"render: {history_revision[:8]}" if history_revision else ""

    sync_result = _object(operation_state.get("syncResult"))
    result_revision = _string(sync_result.get("revision")) or _string(sync.get("revision"))
    last_result = f"to {result_revision[:7]}" if result_revision else ""

    return ArgoApplication(
        namespace=_string(metadata.get("namespace")),
        name=_string(metadata.get("name")),
        health=health_status,
        sync=sync_status,
        autosync_enabled=autosync_enabled,
        revision=_string(sync.get("revision"), "-"),
        comment=comment,
        operation_status=_operation_status(operation, sync_status, health_status),
        last_result=last_result,
        operation=operation,
        operation_started_at=_string(operation_state.get("startedAt")),
        operation_finished_at=_string(operation_state.get("finishedAt")),
        resource_version=_string(metadata.get("resourceVersion")),
        observed_at=_string(status.get("observedAt"))
        or _string(status.get("reconciledAt")),
    )


def parse_application_list(document: JsonObject) -> list[ArgoApplication]:
    return [
        parse_application(_object(item))
        for item in _sequence(document.get("items"))
    ]


def _operation_status(operation: str | None, sync: str, health: str) -> str:
    match operation:
        case "Running" | "Terminating":
            return "Running"
        case "Failed" | "Error":
            return operation
        case "Succeeded":
            if sync == "Synced" and health == "Healthy":
                return "Sync OK"
            return "Synced" if sync == "Synced" else sync
        case _:
            if sync == "Synced" and health == "Healthy":
                return "Sync OK"
            return "Synced" if sync == "Synced" else sync
