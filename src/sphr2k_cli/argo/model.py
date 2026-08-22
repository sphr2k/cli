from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ArgoApplication:
    namespace: str
    name: str
    health: str
    sync: str
    autosync_enabled: bool
    revision: str = "-"
    comment: str = ""
    operation_status: str = ""
    last_result: str = ""
    operation: str | None = None
    operation_started_at: str = ""
    operation_finished_at: str = ""
    resource_version: str = ""
    observed_at: str = ""

    @property
    def key(self) -> str:
        return f"{self.namespace}/{self.name}"

    @property
    def autosync(self) -> str:
        return "on" if self.autosync_enabled else "off"

    @property
    def search_text(self) -> str:
        return " ".join(
            (
                self.key,
                self.health,
                self.sync,
                self.autosync,
                self.revision,
                self.comment,
                self.operation_status,
                self.last_result,
            )
        )

    @property
    def settled(self) -> bool:
        return self.sync == "Synced" and self.health not in {"Progressing", "Unknown"}
