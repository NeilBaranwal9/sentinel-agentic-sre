from __future__ import annotations

import os
from typing import Any

import httpx


class InventoryClient:
    """Async HTTP client to reserve stock in inventory-service."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = 10.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        raw_url = (
            base_url or os.environ.get("INVENTORY_SERVICE_URL") or "http://inventory-service:8003"
        )
        self.base_url = raw_url.rstrip("/")
        self.timeout = timeout
        self._injected_client = client

    async def reserve(
        self,
        sku: str,
        qty: int,
        load_test_tag: str | None = None,
    ) -> dict[str, Any]:
        """Call inventory-service /reserve with trace context propagation."""
        headers: dict[str, str] = {}
        if load_test_tag:
            headers["X-Load-Test"] = load_test_tag

        if self._injected_client is not None:
            resp = await self._injected_client.post(
                f"{self.base_url}/reserve",
                json={"sku": sku, "qty": qty},
                headers=headers,
            )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            return data

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            resp = await client.post(
                f"{self.base_url}/reserve",
                json={"sku": sku, "qty": qty},
                headers=headers,
            )
            resp.raise_for_status()
            result: dict[str, Any] = resp.json()
            return result
