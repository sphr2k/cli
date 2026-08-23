from __future__ import annotations

from dataclasses import dataclass, field


class NoViableShellError(Exception):
    """Neither ``bash`` nor ``sh`` could be verified in the pod."""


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


@dataclass(frozen=True, slots=True)
class ContainerDetail:
    name: str
    image: str
    ready: bool
    restarts: int
    state: str | None


@dataclass(frozen=True, slots=True)
class PodEvent:
    timestamp: str
    type: str
    reason: str
    message: str


@dataclass(frozen=True, slots=True)
class PodDetails:
    namespace: str
    name: str
    node: str
    pod_ip: str
    phase: str
    labels: dict[str, str]
    containers: tuple[ContainerDetail, ...] = ()
    events: tuple[PodEvent, ...] = field(default_factory=tuple)
