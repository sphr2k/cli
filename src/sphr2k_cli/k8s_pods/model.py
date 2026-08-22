from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Pod:
    namespace: str
    name: str
    phase: str
    ready: str
    restarts: int
    age: str
    node: str
    containers: tuple[str, ...]

    @property
    def key(self) -> str:
        return f"{self.namespace}/{self.name}"

    @property
    def search_text(self) -> str:
        return " ".join(
            (
                self.key,
                self.phase,
                self.ready,
                str(self.restarts),
                self.age,
                self.node,
                *self.containers,
            )
        )
