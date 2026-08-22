from __future__ import annotations

import asyncio
from collections.abc import Sequence

from sphr2k_cli.fuzzy_selector import ItemSource

from .client import ArgoClient
from .model import ArgoApplication


class ArgoSource(ItemSource[ArgoApplication]):
    def __init__(self, client: ArgoClient) -> None:
        self.client = client

    async def load(self) -> Sequence[ArgoApplication]:
        return await asyncio.to_thread(self.client.list_applications)
