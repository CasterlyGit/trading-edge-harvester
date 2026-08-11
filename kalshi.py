"""Small dependency-free client for Kalshi's public market feed."""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError


class KalshiError(RuntimeError):
    pass


class KalshiPublicClient:
    # The official docs expose this public production alias alongside external-api.kalshi.com.
    def __init__(self, base_url: str = "https://api.elections.kalshi.com/trade-api/v2", timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}?{urlencode(params)}"
        request = Request(url, headers={"Accept": "application/json", "User-Agent": "EdgeHarvester/0.1"})
        last_error: Exception | None = None
        for attempt in range(3):
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    return json.loads(response.read().decode("utf-8"))
            except HTTPError as exc:
                last_error = exc
                if exc.code != 429 and exc.code < 500:
                    break
            except (URLError, TimeoutError, json.JSONDecodeError) as exc:
                last_error = exc
            time.sleep(0.5 * (2**attempt))
        raise KalshiError(f"Kalshi public feed failed: {last_error}")

    def get_open_events(self, pages: int = 2, limit: int = 200) -> list[dict[str, Any]]:
        pages = max(1, min(pages, 5))
        limit = max(1, min(limit, 1000))
        cursor = ""
        events: list[dict[str, Any]] = []
        for _ in range(pages):
            params: dict[str, Any] = {
                "limit": limit,
                "status": "open",
                "with_nested_markets": "true",
            }
            if cursor:
                params["cursor"] = cursor
            payload = self._get("/events", params)
            events.extend(payload.get("events") or [])
            cursor = payload.get("cursor") or ""
            if not cursor:
                break
        return events

