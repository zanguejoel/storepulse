"""One HTTP client for every integration: timeouts, retries and readable errors."""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

log = logging.getLogger(__name__)

RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

HINTS = {
    401: "The API rejected the credentials. Check the token in .env.",
    403: "The token works but lacks permission. Check the app's API scopes.",
    404: "The URL was not found. Check the store name / API version.",
}


class ApiError(RuntimeError):
    def __init__(self, source: str, message: str, status: int | None = None) -> None:
        super().__init__(f"[{source}] {message}")
        self.source = source
        self.status = status


class ApiClient:
    """
    Thin wrapper around httpx.Client.

    Retries 429s and 5xx responses (honouring Retry-After when the API sends it) and
    network errors, with exponential backoff. Other errors fail fast. `sleep` is
    injectable so tests and the demo never actually wait.
    """

    def __init__(
        self,
        source: str,
        base_url: str,
        headers: dict[str, str],
        *,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 30.0,
    ) -> None:
        self.source = source
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        self.retries = 0
        self._sleep = sleep
        self._http = httpx.Client(base_url=base_url, headers=headers, transport=transport, timeout=timeout)

    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        for attempt in range(self.max_retries + 1):
            last_try = attempt == self.max_retries
            try:
                response = self._http.request(method, url, **kwargs)
            except httpx.TransportError as exc:
                if last_try:
                    raise ApiError(self.source, f"network error after {attempt + 1} attempts: {exc}") from exc
                self._wait(self._backoff(attempt), f"network error ({type(exc).__name__})")
                continue

            if response.status_code in RETRY_STATUSES and not last_try:
                self._wait(self._retry_after(response) or self._backoff(attempt), f"HTTP {response.status_code}")
                continue

            if response.is_error:
                hint = HINTS.get(response.status_code, "")
                raise ApiError(
                    self.source,
                    f"HTTP {response.status_code} on {method} {response.request.url.path}. {hint} "
                    f"Response: {response.text[:300]}".strip(),
                    response.status_code,
                )
            return response

        raise AssertionError("unreachable")  # pragma: no cover

    def get_json(self, url: str, **kwargs: Any) -> Any:
        return self.request("GET", url, **kwargs).json()

    def post_json(self, url: str, payload: Any) -> Any:
        return self.request("POST", url, json=payload).json()

    def close(self) -> None:
        self._http.close()

    def _backoff(self, attempt: int) -> float:
        return min(self.backoff_base * 2**attempt, 60.0)

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            return max(float(value), 0.0)
        except ValueError:
            pass
        try:  # HTTP-date form
            return max((parsedate_to_datetime(value) - datetime.now(UTC)).total_seconds(), 0.0)
        except (TypeError, ValueError):
            return None

    def _wait(self, seconds: float, reason: str) -> None:
        self.retries += 1
        log.warning("%s: %s, retrying in %.1fs", self.source, reason, seconds)
        self._sleep(seconds)
