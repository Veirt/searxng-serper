# Web Search & 1-Based Pagination

Verifies that `general` searches return Serper-backed web results and that
SearXNG's 1-based `pageno` reaches Serper as its 1-based `page` parameter.

## Sub-features

- Results added via the plugin's `post_search` hook appear in `/search?format=json` and in the HTML page.
- Result mapping: Serper `organic[].link/title/snippet` -> SearXNG `url/title/content`.
- `pageno=N` (1-based) forwarded as Serper `page=N`; omitted `pageno` means page 1.

## How to get to it (user POV)

A user searches the SearXNG instance; results come from Google via Serper even
when direct scraping would be blocked, and page 2 of the UI asks Serper for
page 2 of Google's results.

## Driving it with the Docker + fake-Serper harness

```bash
curl -fsS "${BASE_URL}/search?q=probe-failover-p1&categories=general&format=json" \
  -o "${ARTIFACTS_DIR}/web-search-p1.json"
curl -fsS "${BASE_URL}/search?q=probe-pageno2&categories=general&pageno=2&format=json" \
  -o "${ARTIFACTS_DIR}/web-search-p2.json"
curl -fsS "${FAKE_URL}/__requests" -o "${ARTIFACTS_DIR}/fake-server-requests.json"
```

The fake server stamps every canned result with the `page` value it received,
so a 0-based or off-by-one forwarding bug changes the titles/links in the
SearXNG response and fails the check (`web/2/` url prefix, `page 2` title).

## Gotchas

- `search.formats` must include `json` or SearXNG refuses `format=json` with 403 before the plugin runs.
- The wire log (filtered by `body.q`) is the ground truth for what reached Serper; the SearXNG response alone cannot distinguish "plugin sent page 2" from "fake server guessed".
