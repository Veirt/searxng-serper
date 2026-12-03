# SafeSearch Pass-Through

Verifies that SearXNG SafeSearch levels 1 (moderate) and 2 (strict) do NOT
suppress Serper results: the plugin still queries Serper and returns results,
without inventing a SafeSearch provider parameter. The plugin only ever adds
its own results — other engines and SearXNG's global settings are untouched.

## Sub-features

- `safesearch=1` and `safesearch=2` searches still reach Serper and return
  non-empty results (general and images categories).
- The Serper wire body for a filtered search is identical to the same search at
  SafeSearch 0 apart from `q`: only `q`/`page` (plus any `hl`/`gl`/`tbs` the
  query would already carry) — no `safe`, `safesearch`, `gsafe`, or similar key.
- SearXNG's global SafeSearch setting and the other configured engines keep
  working; the plugin changes neither.

## How to get to it (user POV)

An operator who leaves SafeSearch at moderate or strict on their instance still
gets Google results from Serper for those searches. Because Serper's playground
exposes no SafeSearch control, the plugin does not pretend to filter upstream;
it simply returns the same results it would at SafeSearch 0.

## Driving it with the Docker + fake-Serper harness

```bash
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-1&categories=general&safesearch=1&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-1.json"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-2&categories=general&safesearch=2&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-2.json"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-images-1&categories=images&safesearch=1&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-images-1.json"
curl -kfsS "${BASE_URL}/search?q=probe-safesearch-images-2&categories=images&safesearch=2&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-images-2.json"
curl -kfsS "${FAKE_URL}/__requests" -o "${ARTIFACTS_DIR}/fake-server-requests.json"
```

Each scenario is checked against two baselines captured in the same run: a
default `general` search (`probe-html`) and a default `images` search
(`probe-images`). The checks assert that, for every level and category:

- At least one request for the probe's `q` returned `200` at the matching
  backend (`/search` for general, `/images` for images), and the saved SearXNG
  response carries non-empty Serper results (`web/1/*` or `img/1/*`).
- Every request's JSON body equals the baseline body with only `q` replaced,
  proving no SafeSearch provider parameter was added and nothing else changed.

## Gotchas

- Do not treat SafeSearch 1/2 as a skip: after the gating removal the plugin
  must send the request and return results, so an empty result list or a missing
  wire entry is a failure.
- The failed keys from the earlier failover journey may still be cooling when
  these run, so the check asserts *a* `200` request exists rather than pinning
  it to a specific key; a cooling key that has re-entered the ring simply adds
  another attempt with the same body.
- The baseline is a real wire entry from the same run, not a hardcoded body, so
  a change to `page`/`hl`/`gl` handling surfaces here instead of being masked.
