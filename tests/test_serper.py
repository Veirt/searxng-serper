from __future__ import annotations

from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Event

import pytest

from searxng_serper.config import Backend, TimeRange
from searxng_serper.keys import KeyRing
from searxng_serper.serper import HttpResponse, ImageResult, SearchRequest, SerperClient, WebResult


@dataclass(frozen=True)
class Response:
    payload: object
    status_code: int = 200

    def json(self) -> object:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


@dataclass(frozen=True)
class Call:
    url: str
    body: Mapping[str, str | int]
    headers: Mapping[str, str]
    timeout: float


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


class FakePost:
    def __init__(self, *responses: HttpResponse | Exception) -> None:
        self._responses = iter(responses)
        self.calls: list[Call] = []

    @property
    def keys(self) -> list[str]:
        return [call.headers["X-API-KEY"] for call in self.calls]

    def __call__(
        self,
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        self.calls.append(Call(url, json, headers, timeout))
        response = next(self._responses)
        if isinstance(response, Exception):
            raise response
        return response


def test_web_post_contract_and_response_mapping() -> None:
    post = FakePost(
        Response(
            {
                "organic": [
                    {
                        "link": " https://example.test/sxng ",
                        "title": " SearXNG ",
                        "snippet": "Search.",
                    },
                    {"link": "javascript:alert(1)", "title": "Malformed"},
                    {"link": "https:///missing-host", "title": "Malformed"},
                    {"link": "https://example.test/empty-title"},
                    None,
                ],
                "knowledgeGraph": {"title": "Not an organic result"},
                "credits": 1,
            }
        )
    )
    client = SerperClient(KeyRing(["private-test-key"]), post, clock=Clock())
    request = SearchRequest(
        "SearXNG & privacy", pageno=3, time_range=TimeRange.MONTH, hl="fr", gl="ca"
    )

    assert client.search(request) == (WebResult("https://example.test/sxng", "SearXNG", "Search."),)
    assert post.calls == [
        Call(
            "https://google.serper.dev/search",
            {"q": "SearXNG & privacy", "page": 3, "tbs": "qdr:m", "hl": "fr", "gl": "ca"},
            {"X-API-KEY": "private-test-key"},
            10.0,
        )
    ]


def test_images_post_contract_and_response_mapping() -> None:
    post = FakePost(
        Response(
            {
                "images": [
                    {
                        "title": "Lake",
                        "link": "https://example.test/article",
                        "imageUrl": "https://example.test/lake.jpg",
                        "thumbnailUrl": "https://example.test/small.jpg",
                        "source": "Example",
                        "imageWidth": 640,
                        "imageHeight": 480,
                    },
                    {
                        "link": "https://example.test/another-article",
                        "imageUrl": "https://example.test/remote.jpg",
                        "thumbnailUrl": "data:image/png;base64,test",
                        "imageWidth": True,
                        "imageHeight": 480,
                    },
                    {"link": "https://example.test/no-image", "imageUrl": "file:///not-a-result"},
                ]
            }
        )
    )
    client = SerperClient(KeyRing(["images-key"]), post, clock=Clock())

    assert client.search(SearchRequest("lake", backend=Backend.IMAGES)) == (
        ImageResult(
            "https://example.test/article",
            "https://example.test/lake.jpg",
            "Lake",
            "https://example.test/small.jpg",
            "Example",
            "640 x 480",
        ),
        ImageResult("https://example.test/another-article", "https://example.test/remote.jpg"),
    )
    assert post.calls == [
        Call(
            "https://google.serper.dev/images",
            {"q": "lake", "page": 1},
            {"X-API-KEY": "images-key"},
            10.0,
        )
    ]


def test_round_robin_across_successful_searches() -> None:
    post = FakePost(*(Response({"organic": []}) for _ in range(4)))
    client = SerperClient(KeyRing(["alpha", "beta", "gamma"]), post)

    for _ in range(4):
        assert client.search(SearchRequest("query")) == ()

    assert post.keys == ["alpha", "beta", "gamma", "alpha"]


@pytest.mark.parametrize("status", [401, 402, 403, 429])
def test_key_rejection_retries_without_decoding_and_cools_rejected_key(status: int) -> None:
    # An error page need not have a JSON body for key fallback to work.
    post = FakePost(
        Response(RuntimeError("failed responses should not be parsed"), status),
        Response({"organic": [{"link": "https://example.test", "title": "Result"}]}),
        Response({"organic": []}),
    )
    client = SerperClient(KeyRing(["rejected", "healthy"]), post)
    request = SearchRequest("query")

    assert client.search(request) == (WebResult("https://example.test", "Result"),)
    assert client.search(request) == ()
    assert post.keys == ["rejected", "healthy", "healthy"]
    assert post.calls[0].body == post.calls[1].body


def test_http_400_exhausted_credits_fail_over_without_repeating_bad_requests() -> None:
    post = FakePost(
        Response({"message": "Not enough credits"}, 400),
        Response({"organic": []}),
        Response({"organic": []}),
    )
    client = SerperClient(KeyRing(["depleted", "funded"]), post)

    assert client.search(SearchRequest("query")) == ()
    assert client.search(SearchRequest("next query")) == ()
    assert post.keys == ["depleted", "funded", "funded"]


def test_all_keys_rejected_skips_network_until_cooldown_expires() -> None:
    clock = Clock()
    post = FakePost(Response({}, 429), Response({}, 403), Response({"organic": []}))
    ring = KeyRing(["rate-limited", "unauthorized"], cooldown_s=20, clock=clock)
    client = SerperClient(ring, post, clock=clock)
    request = SearchRequest("query")

    assert client.search(request) == ()
    assert client.search(request) == ()
    assert post.keys == ["rate-limited", "unauthorized"]
    clock.now = 20
    assert client.search(request) == ()
    assert post.keys == ["rate-limited", "unauthorized", "rate-limited"]


def test_stale_success_does_not_clear_concurrent_rejection() -> None:
    clock = Clock()
    slow_started, release_slow = Event(), Event()
    calls: list[str] = []

    def post(
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        calls.append(str(json["q"]))
        if json["q"] == "slow":
            slow_started.set()
            assert release_slow.wait(timeout=5)
            return Response({"organic": [{"link": "https://example.test", "title": "Result"}]})
        return Response({}, 429)

    client = SerperClient(KeyRing(["shared"], clock=clock), post, clock=clock)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.search, SearchRequest("slow"))
        try:
            assert slow_started.wait(timeout=5)
            assert client.search(SearchRequest("rejected")) == ()
        finally:
            release_slow.set()
        assert pending.result(timeout=5) == (WebResult("https://example.test", "Result"),)

    assert client.search(SearchRequest("while cooling")) == ()
    assert calls == ["slow", "rejected"]


def test_fallback_skips_key_rejected_by_a_concurrent_search() -> None:
    initial_started, release_initial = Event(), Event()
    calls: list[tuple[str, str]] = []

    def post(
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        query, key = str(json["q"]), headers["X-API-KEY"]
        calls.append((query, key))
        if (query, key) == ("first", "alpha"):
            initial_started.set()
            assert release_initial.wait(timeout=5)
            return Response({}, 429)
        if key == "beta":
            return Response({}, 429)
        return Response({"organic": []})

    clock = Clock()
    client = SerperClient(KeyRing(["alpha", "beta", "gamma"], clock=clock), post, clock=clock)
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.search, SearchRequest("first"))
        try:
            assert initial_started.wait(timeout=5)
            assert client.search(SearchRequest("second")) == ()
        finally:
            release_initial.set()
        assert pending.result(timeout=5) == ()

    assert calls == [
        ("first", "alpha"),
        ("second", "beta"),
        ("second", "gamma"),
        ("first", "gamma"),
    ]


@pytest.mark.parametrize("elapsed", [4.0, 10.0, 11.0])
def test_fallback_uses_only_remaining_timeout_budget(elapsed: float) -> None:
    clock = Clock()
    post = FakePost(Response({}, 429), Response({}))

    def delayed_post(
        url: str,
        *,
        json: Mapping[str, str | int],
        headers: Mapping[str, str],
        timeout: float,
    ) -> HttpResponse:
        if not post.calls:
            clock.now += elapsed
        return post(url, json=json, headers=headers, timeout=timeout)

    client = SerperClient(KeyRing(["first", "second"], clock=clock), delayed_post, clock=clock)

    assert client.search(SearchRequest("query")) == ()
    expected = [10.0, 6.0] if elapsed == 4.0 else [10.0]
    assert [call.timeout for call in post.calls] == expected


@pytest.mark.parametrize(
    "outcome",
    [
        Response("redirect", 302),
        Response({"message": "Bad Request", "statusCode": 400}, 400),
        Response({}, 500),
        Response(ValueError("invalid JSON")),
        Response([]),
        Response({"error": {"message": "Bad response"}}),
        TimeoutError("provider did not respond"),
    ],
)
def test_non_key_failure_is_not_retried(outcome: HttpResponse | Exception) -> None:
    post = FakePost(outcome, Response({"organic": []}))
    client = SerperClient(KeyRing(["first", "second"]), post)

    assert client.search(SearchRequest("query")) == ()
    assert post.keys == ["first"]


def test_logs_never_include_credentials_query_or_raw_provider_errors(
    caplog: pytest.LogCaptureFixture,
) -> None:
    post = FakePost(
        Response({"message": "provider echoed private-rejected"}, 403),
        TimeoutError("query private-query; X-API-KEY: private-healthy"),
    )
    client = SerperClient(KeyRing(["private-rejected", "private-healthy"]), post)

    assert client.search(SearchRequest("private-query")) == ()
    assert len(caplog.records) == 2
    assert "private-" not in caplog.text
