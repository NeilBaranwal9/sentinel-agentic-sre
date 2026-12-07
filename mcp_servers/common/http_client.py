from __future__ import annotations

import asyncio
from typing import Any

import httpx


class UpstreamHTTPError(Exception):
    """Raised when an upstream observability API fails or times out."""


async def fetch_json(
    url: str,
    params: dict[str, Any] | None = None,
    timeout: float = 10.0,
    max_retries: int = 2,
    client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Perform an async GET request returning JSON with bounded timeout and retries."""
    last_exc: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            if client is not None:
                resp = await client.get(url, params=params, timeout=timeout)
            else:
                async with httpx.AsyncClient(timeout=timeout) as owned_client:
                    resp = await owned_client.get(url, params=params)

            if resp.status_code in {502, 503, 504} and attempt < max_retries:
                await asyncio.sleep(0.1 * (attempt + 1))
                continue

            resp.raise_for_status()
            payload = resp.json()
            if not isinstance(payload, dict):
                raise UpstreamHTTPError(
                    f"Expected JSON object from {url}, got {type(payload).__name__}"
                )
            return payload
        except (httpx.TimeoutException, httpx.ConnectError, httpx.HTTPStatusError) as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(0.1 * (attempt + 1))
                continue
            raise UpstreamHTTPError(f"Upstream request to {url} failed: {exc}") from exc

    raise UpstreamHTTPError(f"Upstream request to {url} failed: {last_exc}")
