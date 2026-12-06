"""HTTP with timeouts, retries, and the SEC fair-access User-Agent."""

from __future__ import annotations

import random
import threading
import time
from typing import Callable

import httpx


class HttpClient:
    def __init__(
        self,
        timeout: float,
        retries: int,
        sec_user_agent: str,
        browser_user_agent: str,
        client: httpx.Client | None = None,
        sleeper: Callable[[float], None] | None = None,
    ):
        self.timeout = timeout
        self.retries = max(1, retries)
        self.sec_user_agent = sec_user_agent
        self.browser_user_agent = browser_user_agent
        self._sleeper = sleeper or time.sleep
        self._owns = client is None
        self._client = client or httpx.Client(
            timeout=httpx.Timeout(timeout, connect=min(10.0, timeout)),
            follow_redirects=True,
            headers={"Accept-Encoding": "gzip, deflate"},
        )
        self._lock = threading.Lock()
        self._next_sec = 0.0

    def close(self) -> None:
        if self._owns:
            self._client.close()

    def _pace_sec(self) -> None:
        with self._lock:
            wait = self._next_sec - time.monotonic()
            self._next_sec = max(self._next_sec, time.monotonic()) + 0.25
        if wait > 0:
            self._sleeper(wait)

    def _backoff(self, attempt: int) -> None:
        self._sleeper(min(8.0, 0.8 * (2 ** (attempt - 1))) + random.uniform(0, 0.3))

    def get(
        self,
        url: str,
        *,
        sec: bool = False,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        retries: int | None = None,
    ) -> httpx.Response:
        hdrs = dict(headers or {})
        if sec:
            hdrs["User-Agent"] = self.sec_user_agent
            hdrs.setdefault("Accept", "application/atom+xml,application/xml,application/json,text/html,*/*")
        else:
            hdrs.setdefault("User-Agent", self.browser_user_agent)
            hdrs.setdefault("Accept", "application/rss+xml,application/xml,application/json,text/html,*/*")
        attempts = self.retries if retries is None else max(1, retries)
        last: Exception | None = None
        for attempt in range(1, attempts + 1):
            if sec:
                self._pace_sec()
            try:
                kwargs: dict = {"headers": hdrs}
                if timeout is not None:
                    kwargs["timeout"] = timeout
                response = self._client.get(url, **kwargs)
            except httpx.HTTPError as exc:
                last = exc
                if attempt < attempts:
                    self._backoff(attempt)
                continue
            if response.status_code in (429, 500, 502, 503, 504) and attempt < attempts:
                last = RuntimeError(f"HTTP {response.status_code} {url}")
                self._backoff(attempt)
                continue
            return response
        raise last or RuntimeError(f"请求失败 {url}")

    def get_text(self, url: str, *, sec: bool = False, headers: dict[str, str] | None = None) -> str:
        response = self.get(url, sec=sec, headers=headers)
        if response.status_code == 403:
            raise PermissionError(
                f"403 {url}。访问 SEC 时请把 config.yaml 里的 sec_user_agent 换成带你邮箱的说明。"
            )
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code} {url}")
        response.encoding = response.encoding or "utf-8"
        return response.text

    def get_json(self, url: str, *, sec: bool = False, headers: dict[str, str] | None = None):
        response = self.get(url, sec=sec, headers=headers)
        if response.status_code == 403:
            raise PermissionError(f"403 {url}")
        if response.status_code != 200:
            raise RuntimeError(f"HTTP {response.status_code} {url}")
        return response.json()

    def get_capped(
        self,
        url: str,
        limit: int,
        *,
        sec: bool = False,
        headers: dict[str, str] | None = None,
    ) -> str:
        hdrs = dict(headers or {})
        if sec:
            hdrs["User-Agent"] = self.sec_user_agent
            self._pace_sec()
        else:
            hdrs.setdefault("User-Agent", self.browser_user_agent)
        last: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                with self._client.stream("GET", url, headers=hdrs) as response:
                    if response.status_code == 403:
                        raise PermissionError(f"403 {url}")
                    if response.status_code != 200:
                        raise RuntimeError(f"HTTP {response.status_code} {url}")
                    chunks: list[bytes] = []
                    size = 0
                    for chunk in response.iter_bytes():
                        chunks.append(chunk)
                        size += len(chunk)
                        if size >= limit:
                            break
                return b"".join(chunks)[:limit].decode("utf-8", errors="replace")
            except PermissionError:
                raise
            except httpx.HTTPError as exc:
                last = exc
                if attempt < self.retries:
                    self._backoff(attempt)
        raise last or RuntimeError(f"请求失败 {url}")
