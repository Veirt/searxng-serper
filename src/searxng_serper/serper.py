"""Serper domain types, wire protocol, and client execution."""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Protocol, cast
from urllib.parse import urlsplit

from .config import Backend, TimeRange
from .keys import KeyFailureKind, KeyRing

BASE_URL = "https://google.serper.dev"
_DEFAULT_LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class SearchRequest:
    """Normalized query intent sent to Serper."""

    query: str
    backend: Backend = Backend.SEARCH
    pageno: int = 1
    time_range: TimeRange | None = None
    hl: str = ""
    gl: str = ""

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query must not be empty")
        if isinstance(self.pageno, bool) or self.pageno < 1:
            raise ValueError("pageno must be a positive integer")


@dataclass(frozen=True, slots=True)
class WebResult:
    """Normalized item from Serper's organic results."""

    url: str
    title: str
    content: str = ""


@dataclass(frozen=True, slots=True)
class ImageResult:
    """Normalized item from Serper's image results."""

    url: str
    img_src: str
    title: str = ""
    thumbnail_src: str = ""
    source: str = ""
    resolution: str = ""


SearchResult = WebResult | ImageResult


class HttpResponse(Protocol):
    """Minimal response surface required by the Serper client."""

    @property
    def status_code(self) -> int: ...

    def json(self) -> object: ...


class HttpPost(Protocol):
    """Callable transport seam for Serper JSON requests."""

    def __call__(
        self,
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse: ...


class SerperClient:
    """Execute Serper searches with a single timeout budget across key attempts."""

    def __init__(
        self,
        key_ring: KeyRing,
        http_post: HttpPost,
        *,
        timeout_s: float = 10.0,
        logger: logging.Logger | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(timeout_s, bool) or not math.isfinite(timeout_s) or timeout_s <= 0:
            raise ValueError("timeout_s must be a positive finite number")
        self._key_ring = key_ring
        self._http_post = http_post
        self._timeout_s = timeout_s
        self._logger = _DEFAULT_LOGGER if logger is None else logger
        self._clock = clock

    def search(self, request: SearchRequest) -> tuple[SearchResult, ...]:
        """Try each available key at most once, and only retry key rejections."""
        deadline = self._clock() + self._timeout_s
        keys = self._key_ring.order()
        if not keys:
            return ()

        body = _build_body(request)
        backend = request.backend.value
        url = f"{BASE_URL}/{backend}"
        for attempt, key in enumerate(keys):
            if attempt and not self._key_ring.is_available(key):
                continue
            remaining = deadline - self._clock()
            if remaining <= 0:
                self._logger.warning("Serper timeout budget exhausted (backend=%s)", backend)
                return ()

            try:
                response = self._http_post(
                    url, json=body, headers={"X-API-KEY": key}, timeout=remaining
                )
            except Exception:
                # Transport exceptions and provider bodies can include request credentials.
                self._logger.warning("Serper transport failed (backend=%s)", backend)
                return ()

            status = response.status_code
            kind = _key_failure(response, status)
            if kind is not None:
                self._key_ring.mark_failed(key, kind=kind)
                self._logger.warning("Serper key rejected (status=%d, backend=%s)", status, backend)
                continue
            if status != 200:
                self._logger.warning(
                    "Serper upstream error (status=%d, backend=%s)", status, backend
                )
                return ()
            return self._parse_success(response, request.backend)
        return ()

    def _parse_success(self, response: HttpResponse, backend: Backend) -> tuple[SearchResult, ...]:
        try:
            payload = _as_mapping(response.json())
        except (ValueError, TypeError):
            payload = None
        code = payload.get("statusCode") if payload is not None else None
        if payload is None or "error" in payload or (isinstance(code, int) and code >= 400):
            self._logger.warning(
                "Serper returned an invalid search payload (backend=%s)", backend.value
            )
            return ()
        return _parse_results(payload, backend)


def _key_failure(response: HttpResponse, status: int) -> KeyFailureKind | None:
    if status == 429:
        return KeyFailureKind.RATE_LIMIT
    if status in (401, 402, 403):
        return KeyFailureKind.AUTH
    if status == 400:
        try:
            body = _as_mapping(response.json())
        except (ValueError, TypeError):
            return None
        # Serper sometimes reports depleted credits as HTTP 400, not 429.
        if (
            body is not None
            and _clean_str(body.get("message")).rstrip(".").lower() == "not enough credits"
        ):
            return KeyFailureKind.AUTH
    return None


def _build_body(request: SearchRequest) -> dict[str, str | int]:
    body: dict[str, str | int] = {"q": request.query, "page": request.pageno}
    if request.time_range is not None:
        body["tbs"] = request.time_range.to_tbs()
    if request.hl:
        body["hl"] = request.hl
    if request.gl:
        body["gl"] = request.gl
    return body


def _parse_results(payload: Mapping[object, object], backend: Backend) -> tuple[SearchResult, ...]:
    field, parse = (
        ("images", _image_result) if backend is Backend.IMAGES else ("organic", _web_result)
    )
    items = payload.get(field)
    if not isinstance(items, list):
        return ()

    results: list[SearchResult] = []
    for value in cast(list[object], items):
        item = _as_mapping(value)
        if item is not None and (result := parse(item)) is not None:
            results.append(result)
    return tuple(results)


def _web_result(item: Mapping[object, object]) -> WebResult | None:
    url = _http_url(item.get("link"))
    title = _clean_str(item.get("title"))
    if not url or not title:
        return None
    return WebResult(url=url, title=title, content=_clean_str(item.get("snippet")))


def _image_result(item: Mapping[object, object]) -> ImageResult | None:
    url = _http_url(item.get("link"))
    img_src = _http_url(item.get("imageUrl"))
    if not url or not img_src:
        return None
    return ImageResult(
        url=url,
        img_src=img_src,
        title=_clean_str(item.get("title")),
        thumbnail_src=_http_url(item.get("thumbnailUrl")),
        source=_clean_str(item.get("source")),
        resolution=_format_resolution(item.get("imageWidth"), item.get("imageHeight")),
    )


def _as_mapping(value: object) -> Mapping[object, object] | None:
    return cast(Mapping[object, object], value) if isinstance(value, Mapping) else None


def _clean_str(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _http_url(value: object) -> str:
    candidate = _clean_str(value)
    if not candidate:
        return ""
    try:
        parsed = urlsplit(candidate)
    except ValueError:
        return ""
    return candidate if parsed.scheme in {"http", "https"} and parsed.hostname else ""


def _format_resolution(width: object, height: object) -> str:
    if type(width) is int and type(height) is int and width > 0 and height > 0:
        return f"{width} x {height}"
    return ""
