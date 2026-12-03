"""SearXNG external plugin adapter for Serper."""

from __future__ import annotations

import importlib
import logging
import threading
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol, cast

from .config import ConfigError, SerperConfig, TimeRange, load_config
from .keys import KeyRing
from .serper import (
    HttpPost,
    HttpResponse,
    ImageResult,
    SearchRequest,
    SearchResult,
    SerperClient,
    WebResult,
)


class _PluginInfoProto:
    def __init__(
        self,
        *,
        id: str,
        name: str,
        description: str,
        preference_section: str | None = "general",
    ) -> None: ...


class _PluginBase:
    id: str = ""
    active: bool = False
    log: logging.Logger
    info: object

    def __init__(self, plg_cfg: object) -> None:
        for name, value in getattr(plg_cfg, "__dict__", {}).items():
            setattr(self, name, value)

    def init(self, app: object) -> bool:
        return True


if TYPE_CHECKING:
    Plugin = _PluginBase
    PluginInfo = _PluginInfoProto
else:
    try:  # pragma: no cover - exercised when SearXNG is installed.
        from searx.plugins import Plugin, PluginInfo
    except ImportError:  # pragma: no cover - keeps package importable outside SearXNG.

        @dataclass
        class PluginInfo:
            """Minimal compatibility stand-in for tests outside SearXNG."""

            id: str
            name: str
            description: str
            preference_section: str | None = "general"

        Plugin = _PluginBase


class _CounterStorage(Protocol):
    def configure(self, *args: str) -> None: ...


class _MetricsModule(Protocol):
    @property
    def counter_storage(self) -> _CounterStorage | None: ...

    def counter(self, *args: str) -> int: ...


class _ResultTypesModule(Protocol):
    @property
    def Image(self) -> Callable[..., object]: ...

    @property
    def MainResult(self) -> Callable[..., object]: ...


class _SettingsModule(Protocol):
    def get(self, key: str, default: object = ...) -> object: ...


class _UnsetType:
    pass


_UNSET = _UnsetType()


class SearxHost:
    """Dependency seam around SearXNG runtime globals (settings, network, metrics, types)."""

    def __init__(
        self,
        *,
        settings: Mapping[str, object] | _UnsetType | None = _UNSET,
        http_post: HttpPost | _UnsetType | None = _UNSET,
        metrics: _MetricsModule | _UnsetType | None = _UNSET,
        result_types: _ResultTypesModule | _UnsetType | None = _UNSET,
    ) -> None:
        self._settings = settings
        self._http_post = http_post
        self._metrics = metrics
        self._result_types = result_types
        self._metrics_lock = threading.Lock()

    def read_settings(self) -> dict[str, object] | None:
        """Read ``serper`` config from SearXNG settings, or ``None`` if unavailable."""
        raw_config: object
        if not isinstance(self._settings, _UnsetType):
            if self._settings is None:
                return None
            raw_config = self._settings.get("serper", {})
        else:
            try:
                searx_mod = importlib.import_module("searx")
            except ImportError:
                return None
            searx_settings = cast(_SettingsModule | None, getattr(searx_mod, "settings", None))
            raw_config = searx_settings.get("serper", {}) if searx_settings is not None else {}

        if raw_config is None:
            return {}
        if not isinstance(raw_config, Mapping):
            raise ConfigError("settings['serper'] must be a mapping")

        raw_map = cast(Mapping[object, object], raw_config)
        return {str(key): value for key, value in raw_map.items()}

    def http_post(
        self,
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        """Execute an HTTP POST via injected transport or ``searx.network.post``."""
        if not isinstance(self._http_post, _UnsetType) and self._http_post is not None:
            return self._http_post(url, json=json, headers=headers, timeout=timeout)
        return _searx_http_post(url, json=json, headers=headers, timeout=timeout)

    def ensure_score_metric(self, plugin_id: str) -> None:
        """Register SearXNG's ``plugin: <id>`` score counter once, thread-safely."""
        metrics = self._resolve_metrics()
        if metrics is None or metrics.counter_storage is None:
            return

        labels = ("engine", f"plugin: {plugin_id}", "score")
        with self._metrics_lock:
            try:
                metrics.counter(*labels)
            except KeyError:
                metrics.counter_storage.configure(*labels)

    def convert_results(self, results: Sequence[SearchResult]) -> list[object]:
        """Convert normalized results into SearXNG ``result_types`` or legacy dicts."""
        if not results:
            return []

        result_types = self._resolve_result_types()
        if result_types is None:
            return [_result_to_dict(item) for item in results]

        converted: list[object] = []
        for item in results:
            if isinstance(item, ImageResult):
                converted.append(
                    result_types.Image(
                        url=item.url,
                        title=item.title,
                        img_src=item.img_src,
                        thumbnail_src=item.thumbnail_src,
                        source=item.source,
                        resolution=item.resolution,
                    )
                )
            else:
                converted.append(
                    result_types.MainResult(
                        url=item.url,
                        title=item.title,
                        content=item.content,
                    )
                )
        return converted

    def _resolve_metrics(self) -> _MetricsModule | None:
        if not isinstance(self._metrics, _UnsetType):
            return self._metrics
        try:
            searx_mod = importlib.import_module("searx")
        except ImportError:
            return None
        return cast(_MetricsModule | None, getattr(searx_mod, "metrics", None))

    def _resolve_result_types(self) -> _ResultTypesModule | None:
        if not isinstance(self._result_types, _UnsetType):
            return self._result_types
        try:
            module = importlib.import_module("searx.result_types")
        except ImportError:
            return None
        return cast(_ResultTypesModule, cast(object, module))


@dataclass(frozen=True, slots=True)
class _PluginRuntime:
    config: SerperConfig
    client: SerperClient


class SXNGPlugin(Plugin):
    """SearXNG plugin that appends Serper web or image results."""

    id = "serper"

    def __init__(self, plg_cfg: object, *, host: SearxHost | None = None) -> None:
        super().__init__(plg_cfg)
        self.info = PluginInfo(
            id=self.id,
            name="Serper Google results",
            description=(
                "Fetches Google web or image results from Serper and adds them to SearXNG results."
            ),
            preference_section="general",
        )
        if not hasattr(self, "log"):
            pkg_name = __package__ or "searxng_serper"
            self.log = logging.getLogger(f"{pkg_name}.{self.id}")
        self._host = SearxHost() if host is None else host
        self._runtime: _PluginRuntime | None = None

    @property
    def config(self) -> SerperConfig | None:
        """Return the active validated configuration, or ``None`` if unconfigured."""
        return None if self._runtime is None else self._runtime.config

    @property
    def configured(self) -> bool:
        """Whether the plugin holds a valid Serper configuration."""
        return self._runtime is not None

    def init(self, app: object) -> bool:
        """Load top-level ``serper:`` settings and activate only when valid."""
        try:
            raw_config = self._host.read_settings()
        except ConfigError as exc:
            self.log.warning("Serper plugin disabled: %s", exc)
            self._runtime = None
            return False

        if raw_config is None:
            self._runtime = None
            return False
        return self.configure(raw_config)

    def configure(
        self,
        config: Mapping[str, object],
        environ: Mapping[str, str] | None = None,
        *,
        http_post: HttpPost | None = None,
    ) -> bool:
        """Validate ``config`` and atomically activate or disable the plugin runtime."""
        parsed = load_config(config, environ=environ, logger=self.log)
        if parsed is None:
            self._runtime = None
            return False

        key_ring = KeyRing(parsed.api_keys, cooldown_s=parsed.key_cooldown_s)
        transport = self._host.http_post if http_post is None else http_post
        client = SerperClient(
            key_ring,
            transport,
            timeout_s=parsed.timeout_s,
            logger=self.log,
        )
        self._runtime = _PluginRuntime(config=parsed, client=client)
        return True

    def post_search(self, request: object, search: object) -> list[object]:
        """Fetch Serper results for the current SearXNG search query."""
        runtime = self._runtime
        if runtime is None:
            return []

        result_container = getattr(search, "result_container", None)
        if getattr(result_container, "redirect_url", None):
            return []

        search_request = _build_search_request(search, runtime.config)
        if search_request is None:
            return []

        results = runtime.client.search(search_request)
        if not results:
            return []

        if result_container is not None:
            result_container.paging = True

        self._host.ensure_score_metric(self.id)
        return self._host.convert_results(results)


def _searx_http_post(
    url: str,
    *,
    json: Mapping[str, str | int],
    headers: Mapping[str, str],
    timeout: float,
) -> HttpResponse:
    network_mod = importlib.import_module("searx.network")
    network_post = cast(Callable[..., HttpResponse], network_mod.post)

    return network_post(
        url,
        json=json,
        headers=headers,
        allow_redirects=False,
        timeout=timeout,
        raise_for_httperror=False,
    )


def _build_search_request(search: object, config: SerperConfig) -> SearchRequest | None:
    search_query = getattr(search, "search_query", None)
    if search_query is None:
        return None

    raw_query = getattr(search_query, "query", None)
    if not isinstance(raw_query, str) or not raw_query.strip():
        return None

    # The Serper playground does not expose a SafeSearch control.
    if getattr(search_query, "safesearch", 0) not in (0, "0"):
        return None

    categories = _extract_categories(search_query)
    backend = config.backend.resolve(categories)
    pageno = _extract_pageno(search_query)
    time_range = _extract_time_range(search_query)
    hl, gl = _extract_locale(search_query, config)

    return SearchRequest(
        query=raw_query.strip(),
        backend=backend,
        pageno=pageno,
        time_range=time_range,
        hl=hl,
        gl=gl,
    )


def _extract_categories(search_query: object) -> tuple[str, ...]:
    categories = getattr(search_query, "categories", ())
    if isinstance(categories, str):
        return (categories,)
    if isinstance(categories, Iterable):
        items = cast(Iterable[object], categories)
        return tuple(str(cat) for cat in items)
    return ()


def _extract_pageno(search_query: object) -> int:
    raw = getattr(search_query, "pageno", 1)
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        return 1
    try:
        page = int(raw)
    except ValueError:
        return 1
    return max(page, 1)


def _extract_time_range(search_query: object) -> TimeRange | None:
    raw = getattr(search_query, "time_range", None)
    if not isinstance(raw, str) or not raw:
        return None
    try:
        return TimeRange(raw)
    except ValueError:
        return None


def _extract_locale(search_query: object, config: SerperConfig) -> tuple[str, str]:
    locale = getattr(search_query, "locale", None)
    language = getattr(locale, "language", None)
    if isinstance(language, str) and language:
        territory = getattr(locale, "territory", None)
        region = (
            territory.lower() if isinstance(territory, str) and _is_country_code(territory) else ""
        )
        return language.lower(), region or config.country

    raw_lang = getattr(search_query, "lang", "")
    lang = raw_lang.strip().lower().replace("_", "-") if isinstance(raw_lang, str) else ""
    parts = [part for part in lang.split("-") if part]
    if not parts or lang in {"all", "auto"}:
        return config.language, config.country

    region = next((part for part in parts[1:] if _is_country_code(part)), "")
    return parts[0], region or config.country


def _is_country_code(part: str) -> bool:
    return len(part) == 2 and part.isascii() and part.isalpha()


def _result_to_dict(item: SearchResult) -> dict[str, str]:
    if isinstance(item, WebResult):
        return {
            "url": item.url,
            "title": item.title,
            "content": item.content,
        }
    result: dict[str, str] = {
        "template": "images.html",
        "url": item.url,
        "title": item.title,
        "img_src": item.img_src,
        "thumbnail_src": item.thumbnail_src,
        "source": item.source,
    }
    if item.resolution:
        result["resolution"] = item.resolution
    return result
