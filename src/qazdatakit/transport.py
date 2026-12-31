import logging
import math
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from threading import Thread
from time import monotonic, sleep
from typing import TypeVar, cast
from urllib.parse import urlsplit

import httpx

from .catalog import FetchError

CACHE_BYTES = 48_000_000
CACHE_ENTRIES = 16


T = TypeVar("T")


@dataclass(slots=True)
class _CacheEntry:
    expires: float
    body: bytes
    received: str
    parser: Callable[[bytes], object] | None = None
    parsed: object = None


def _cache_ttl(headers: httpx.Headers, ttl: float) -> float:
    """Cap local reuse by explicit publisher limits. Respect publisher cache directives."""
    max_age = None
    for directive in headers.get("cache-control", "").split(","):
        name, _, value = directive.partition("=")
        name = name.strip().lower()
        if name in ("no-cache", "no-store"):
            return 0
        if name == "max-age":
            value = value.strip()
            if max_age is not None or not value.isdecimal() or len(value) > 12:
                return 0
            max_age = int(value)
    if max_age is None:
        return ttl
    age = headers.get("age", "0").strip()
    if not age.isdecimal() or len(age) > 12:
        return 0
    return min(ttl, max(0, max_age - int(age)))


def _version() -> str:
    try:
        return version("qazdatakit")
    except PackageNotFoundError:
        return "dev"


def guard(response: httpx.Response) -> None:
    if response.has_redirect_location:
        target = response.url.join(response.headers["location"])
        if (target.scheme, target.host, target.port) != (
            "https",
            response.url.host,
            None,
        ) or target.userinfo:
            raise FetchError("Refused external redirect")


class NotModified(Exception):
    """A conditional request matched the previously verified capture."""


class Transport:
    def __init__(
        self,
        timeout: float,
        retries: int,
        ttl: float,
        transport: httpx.BaseTransport | None,
        request_budget: float = 45,
        batch_budget: float = 300,
    ):
        if (
            type(retries) is not int
            or not 0 <= retries <= 5
            or not 0 < timeout < math.inf
            or not 0 < request_budget < math.inf
            or not 0 < batch_budget < math.inf
            or not 0 <= ttl < math.inf
        ):
            raise ValueError("Invalid network settings")
        self.http = httpx.Client(
            follow_redirects=True,
            max_redirects=3,
            event_hooks={"response": [guard]},
            timeout=timeout,
            transport=transport,
            headers={"User-Agent": f"QazDataKit/{_version()}"},
        )
        self.timeout = timeout
        self.request_budget = request_budget
        self.batch_budget = batch_budget
        self._deadline: float | None = None
        self._failed: dict[str, str] = {}
        self._pending: dict[str, Thread] = {}
        self.retries = retries
        self.ttl = ttl
        self.cache: dict[str, _CacheEntry] = {}
        self.requests: dict[str, str] = {}
        self.condition: tuple[str, dict[str, str]] | None = None
        self.validators: dict[str, dict[str, str]] = {}
        self.min_interval = 0.0
        self._last_request: dict[str, float] = {}

    @contextmanager
    def batch(self) -> Iterator[None]:
        """Nested calls share a deadline and failures only for this operation."""
        if self._deadline is not None:
            yield
            return
        self._deadline = monotonic() + self.batch_budget
        try:
            yield
        finally:
            self._deadline = None
            self._failed.clear()

    def read(self, url: str) -> bytes:
        if url in self._failed:
            raise FetchError(f"Earlier failure in this batch: {self._failed[url]}")
        now = monotonic()
        deadline = now + self.request_budget
        if self._deadline is not None:
            if now >= self._deadline:
                raise FetchError(f"Batch deadline exceeded before {url}")
            deadline = min(deadline, self._deadline)
        entry = self.cache.pop(url, None)
        if entry is not None and monotonic() < entry.expires:
            self.cache[url] = entry
            self.requests[url] = entry.received
            return entry.body
        try:
            host = urlsplit(url).netloc
            delay = self._last_request.get(host, 0.0) + self.min_interval - monotonic()
            if self.min_interval and host in self._last_request and delay > 0:
                if delay >= deadline - monotonic():
                    raise FetchError("Rate limit exceeds request deadline")
                sleep(delay)
            self._last_request[host] = monotonic()
            body, ttl, validators = self._bounded_download(url, deadline)
            self.validators[url] = validators
        except FetchError as exc:
            if self._deadline is not None:
                self._failed[url] = str(exc)
            raise
        received = datetime.now(UTC).isoformat()
        self.requests[url] = received
        if ttl and len(body) <= CACHE_BYTES:
            now = monotonic()
            for key, cached in list(self.cache.items()):
                if cached.expires <= now:
                    del self.cache[key]
            size = sum(len(item.body) for item in self.cache.values())
            while len(self.cache) >= CACHE_ENTRIES or size + len(body) > CACHE_BYTES:
                size -= len(self.cache.pop(next(iter(self.cache))).body)
            self.cache[url] = _CacheEntry(now + ttl, body, received)
        return body

    def read_parsed(self, url: str, parser: Callable[[bytes], T]) -> T:
        """Share a read-only parse only while its HTTP response is reusable."""
        body = self.read(url)
        entry = self.cache.get(url)
        if entry is None or entry.body is not body:
            return parser(body)
        if entry.parser is parser:
            return cast(T, entry.parsed)
        result = parser(body)
        entry.parser = parser
        entry.parsed = result
        return result

    def _bounded_download(
        self, url: str, deadline: float
    ) -> tuple[bytes, float, dict[str, str]]:
        # DNS and a trickling body can outlast HTTPX phase timeouts. Only the
        # caller commits bytes. A late request should not block unrelated URLs.
        self._pending = {
            key: thread for key, thread in self._pending.items() if thread.is_alive()
        }
        if url in self._pending:
            raise FetchError(f"Previous request still pending at {url}")
        if len(self._pending) >= 4:
            raise FetchError(f"Too many pending requests before {url}")
        result: Future[tuple[bytes, float, dict[str, str]]] = Future()

        headers = (
            self.condition[1] if self.condition and self.condition[0] == url else {}
        )

        def run() -> None:
            try:
                result.set_result(self._download(url, deadline, headers))
            except (
                NotModified,
                FetchError,
                httpx.HTTPError,
                OSError,
                ValueError,
            ) as exc:
                result.set_exception(exc)
            except BaseException as exc:
                logging.getLogger(__name__).exception(
                    "Unexpected download worker error"
                )
                result.set_exception(exc)

        worker = Thread(target=run, daemon=True)
        worker.start()
        try:
            response = result.result(timeout=max(0, deadline - monotonic()))
        except TimeoutError as exc:
            self._pending[url] = worker
            raise FetchError(f"Request deadline exceeded at {url}") from exc
        if monotonic() >= deadline:
            raise FetchError(f"Request deadline exceeded at {url}")
        return response

    def _download(
        self, url: str, deadline: float, headers: dict[str, str]
    ) -> tuple[bytes, float, dict[str, str]]:
        for attempt in range(self.retries + 1):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise FetchError(f"Request deadline exceeded at {url}")
            try:
                with self.http.stream(
                    "GET", url, headers=headers, timeout=min(self.timeout, remaining)
                ) as response:
                    if response.status_code == 304 and headers and not response.history:
                        raise NotModified
                    response.raise_for_status()
                    if response.status_code != 200:
                        raise FetchError(
                            f"Expected full HTTP 200, got {response.status_code} at {url}"
                        )
                    buf = bytearray()
                    for chunk in response.iter_bytes():
                        if monotonic() >= deadline:
                            raise FetchError(f"Request deadline exceeded at {url}")
                        if len(buf) + len(chunk) > 24_000_000:
                            raise FetchError("Response exceeds 24 MB")
                        buf.extend(chunk)
                    validators = {}
                    if (
                        not response.history
                        and "no-store"
                        not in response.headers.get("cache-control", "").lower()
                    ):
                        for field, header in (
                            ("etag", "If-None-Match"),
                            ("last-modified", "If-Modified-Since"),
                        ):
                            value = response.headers.get(field)
                            if (
                                value
                                and value.isascii()
                                and value.isprintable()
                                and len(value) <= 512
                            ):
                                validators[header] = value
                    return (
                        bytes(buf),
                        _cache_ttl(response.headers, self.ttl),
                        validators,
                    )
            except httpx.TooManyRedirects as exc:
                raise FetchError(f"Too many redirects at {url}") from exc
            except httpx.HTTPError as exc:
                delay = 0.5 * 2**attempt
                if isinstance(exc, httpx.HTTPStatusError):
                    status = exc.response.status_code
                    retry = exc.response.headers.get("retry-after")
                    if status not in (429, 500, 502, 503, 504) or (
                        retry
                        and (not retry.isdecimal() or len(retry) > 2 or int(retry) > 10)
                    ):
                        raise FetchError(f"HTTP {status} at {url}") from exc
                    if retry:
                        delay = max(delay, float(retry))
                if attempt == self.retries:
                    raise FetchError(f"{exc} at {url}") from exc
                if delay >= deadline - monotonic():
                    raise FetchError(
                        f"Retry exceeds request deadline at {url}"
                    ) from exc
                sleep(delay)
        raise FetchError("Request failed")
