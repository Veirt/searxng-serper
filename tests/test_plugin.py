from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from searxng_serper import SXNGPlugin
from searxng_serper.plugin import SearxHost
from searxng_serper.serper import HttpResponse


@dataclass(frozen=True)
class Response:
    payload: object
    status_code: int = 200

    def json(self) -> object:
        return self.payload


def _search(**query_fields: object) -> SimpleNamespace:
    fields: dict[str, object] = {"query": " test query ", "categories": ["general"]}
    fields.update(query_fields)
    return SimpleNamespace(
        search_query=SimpleNamespace(**fields),
        result_container=SimpleNamespace(redirect_url=None, paging=False),
    )


def test_plugin_can_import_and_stay_disabled_outside_searxng() -> None:
    plugin = SXNGPlugin(SimpleNamespace(active=True), host=SearxHost(settings=None))
    assert plugin.id == "serper"
    assert not plugin.init(None)
    assert not plugin.configured
    assert plugin.post_search(None, _search()) == []


def test_empty_settings_block_uses_environment_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SERPER_API_KEYS", raising=False)
    monkeypatch.setenv("SERPER_API_KEY", "environment-key")
    plugin = SXNGPlugin(SimpleNamespace(active=True), host=SearxHost(settings={"serper": None}))
    assert plugin.init(None)


def test_invalid_top_level_settings_disable_plugin() -> None:
    plugin = SXNGPlugin(
        SimpleNamespace(active=True), host=SearxHost(settings={"serper": "wrong type"})
    )
    assert not plugin.init(None)
    assert plugin.config is None


@pytest.mark.parametrize(
    ("safesearch", "backend", "field"),
    [
        (0, "search", "organic"),
        (1, "search", "organic"),
        (2, "search", "organic"),
        (2, "images", "images"),
    ],
)
def test_post_search_returns_results_at_every_safesearch_level(
    safesearch: int, backend: str, field: str
) -> None:
    calls: list[tuple[str, Mapping[str, str | int]]] = []

    def post(
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        calls.append((url, json))
        if field == "images":
            return Response(
                {
                    "images": [
                        {
                            "link": "https://example.test/post",
                            "imageUrl": "https://example.test/p.png",
                        }
                    ]
                }
            )
        return Response({"organic": [{"link": "https://example.test", "title": "Result"}]})

    host = SearxHost(settings={"serper": {"api_key": "test"}}, http_post=post, result_types=None)
    plugin = SXNGPlugin(SimpleNamespace(active=True), host=host)
    assert plugin.init(None)

    categories = ["images"] if backend == "images" else ["general"]
    expected = (
        [
            {
                "template": "images.html",
                "url": "https://example.test/post",
                "title": "",
                "img_src": "https://example.test/p.png",
                "thumbnail_src": "",
                "source": "",
            }
        ]
        if field == "images"
        else [{"url": "https://example.test", "title": "Result", "content": ""}]
    )

    query = _search(safesearch=safesearch, categories=categories)
    assert plugin.post_search(None, query) == expected
    assert calls == [(f"https://google.serper.dev/{backend}", {"q": "test query", "page": 1})]


def test_post_search_skips_blank_and_redirected_queries() -> None:
    plugin = SXNGPlugin(SimpleNamespace(active=True))

    def no_post(*args: object, **kwargs: object) -> HttpResponse:
        pytest.fail("a skipped query must not reach Serper")

    assert plugin.configure({"api_key": "test"}, environ={}, http_post=no_post)
    redirected = _search(query="!ddg hello")
    redirected.result_container.redirect_url = "https://duckduckgo.com/?q=hello"
    assert plugin.post_search(None, redirected) == []
    assert plugin.post_search(None, _search(query=" ")) == []


def test_plugin_maps_images_and_enables_paging() -> None:
    calls: list[tuple[str, Mapping[str, str | int], str]] = []

    def post(
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        calls.append((url, json, headers["X-API-KEY"]))
        return Response(
            {
                "images": [
                    {"link": "https://example.test/post", "imageUrl": "https://example.test/p.png"}
                ]
            }
        )

    host = SearxHost(settings={"serper": {"api_key": "test"}}, http_post=post, result_types=None)
    plugin = SXNGPlugin(SimpleNamespace(active=True), host=host)
    assert plugin.init(None)
    query = _search(pageno=2, categories=["images"], lang="fr-CA", time_range="week")

    assert plugin.post_search(None, query) == [
        {
            "template": "images.html",
            "url": "https://example.test/post",
            "title": "",
            "img_src": "https://example.test/p.png",
            "thumbnail_src": "",
            "source": "",
        }
    ]
    assert query.result_container.paging is True
    assert calls == [
        (
            "https://google.serper.dev/images",
            {"q": "test query", "page": 2, "hl": "fr", "gl": "ca", "tbs": "qdr:w"},
            "test",
        )
    ]


def test_plugin_uses_configured_backend_locale_and_env_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, Mapping[str, str | int], str]] = []

    def post(
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        key = headers["X-API-KEY"]
        calls.append((url, json, key))
        if key == "throttled":
            return Response({}, 429)
        return Response({"organic": [{"link": "https://example.test", "title": "Result"}]})

    monkeypatch.setenv("SERPER_API_KEYS", '["throttled", "working"]')
    host = SearxHost(
        settings={"serper": {"backend": "search", "language": "id", "country": "ID"}},
        http_post=post,
        result_types=None,
    )
    plugin = SXNGPlugin(SimpleNamespace(active=True), host=host)
    assert plugin.init(None)
    search = _search(categories=["images"], lang="auto")

    expected = [{"url": "https://example.test", "title": "Result", "content": ""}]
    assert plugin.post_search(None, search) == expected
    assert plugin.post_search(None, search) == expected
    assert search.result_container.paging is True
    numeric_region = _search(locale=SimpleNamespace(language="es", territory="419"))
    assert plugin.post_search(None, numeric_region) == expected
    assert calls[:-1] == [
        (
            "https://google.serper.dev/search",
            {"q": "test query", "page": 1, "hl": "id", "gl": "id"},
            key,
        )
        for key in ("throttled", "working", "working")
    ]
    assert calls[-1] == (
        "https://google.serper.dev/search",
        {"q": "test query", "page": 1, "hl": "es", "gl": "id"},
        "working",
    )
    assert not plugin.configure({"backend": "invalid"}, environ={})
    assert plugin.post_search(None, search) == []
