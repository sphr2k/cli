# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false
from __future__ import annotations

import asyncio

from sphr2k_cli.fuzzy_selector import ItemSource

from .client import K8sPodsClient
from .model import Pod


class PodsSource(ItemSource[Pod]):
    def __init__(self, client: K8sPodsClient, namespace: str | None = None) -> None:
        self.client = client
        self.namespace = namespace

    async def load(self) -> list[Pod]:
        return await asyncio.to_thread(self.client.list_pods, self.namespace)
