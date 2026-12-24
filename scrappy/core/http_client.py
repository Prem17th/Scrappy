from __future__ import annotations

import asyncio
from typing import Any

from curl_cffi.requests import AsyncSession


class HttpClient:
    """Async curl_cffi wrapper with Chrome TLS impersonation and exponential backoff."""

    def __init__(self, timeout: int = 20, max_retries: int = 3, impersonate: str = "chrome"):
        self.timeout = timeout
        self.max_retries = max_retries
        self.impersonate = impersonate
        self._session: AsyncSession | None = None

    async def __aenter__(self) -> HttpClient:
        self._session = AsyncSession(impersonate=self.impersonate, timeout=self.timeout)
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def request(self, method: str, url: str, **kwargs: Any):
        if self._session is None:
            self._session = AsyncSession(impersonate=self.impersonate, timeout=self.timeout)
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                resp = await self._session.request(method, url, **kwargs)
                if resp.status_code in (429, 500, 502, 503, 504):
                    raise RuntimeError(f"HTTP {resp.status_code} for {url}")
                return resp
            except Exception as exc:
                last_exc = exc
                if attempt < self.max_retries - 1:
                    await asyncio.sleep(2**attempt)
        raise RuntimeError(f"Request failed after {self.max_retries} attempts: {url}") from last_exc

    async def get_text(self, url: str, **kwargs: Any) -> str:
        resp = await self.request("GET", url, **kwargs)
        return resp.text

    async def get_json(self, url: str, **kwargs: Any) -> Any:
        resp = await self.request("GET", url, **kwargs)
        return resp.json()

    async def post_json(self, url: str, **kwargs: Any) -> Any:
        resp = await self.request("POST", url, **kwargs)
        return resp.json()
