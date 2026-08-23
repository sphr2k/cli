from __future__ import annotations

import asyncio
from collections.abc import Sequence

from sphr2k_cli.fuzzy_selector import ItemSource

from .client import PodClient
from .model import Pod


class PodsSource(ItemSource[Pod]):
    def __init__(self, client: PodClient, namespace: str | None = None) -> None:
        self.client = client
        self.namespace = namespace

    async def load(self) -> Sequence[Pod]:
        return await asyncio.to_thread(self.client.list_pods, self.namespace)
