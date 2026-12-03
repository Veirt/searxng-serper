# SafeSearch Skip (Regression)

Verifies that SearXNG SafeSearch levels 1 (moderate) and 2 (strict) make the
plugin skip Serper entirely instead of forwarding a filter upstream.

## Sub-features

- `safesearch=1` and `safesearch=2` searches produce zero requests to Serper.
- The search completes cleanly (HTTP 200) with an empty result list.

## How to get to it (user POV)

An operator who enables SafeSearch on their instance gets no Serper results
for filtered searches; the official Serper playground exposes no SafeSearch
control, so the plugin deliberately sends nothing rather than pretending.

## Driving it with the Docker + fake-Serper harness

```bash
curl -fsS "${BASE_URL}/search?q=probe-safesearch-1&categories=general&safesearch=1&format=json" \
  -o "${ARTIFACTS_DIR}/safesearch-1.json"
curl -fsS "${FAKE_URL}/__requests" -o "${ARTIFACTS_DIR}/fake-server-requests.json"
```

The checks assert the wire log contains no entry with
`body.q == probe-safesearch-1` (nor `probe-safesearch-2`) and that the saved
SearXNG responses have empty `results`.

## Gotchas

- Use SafeSearch 0 / default for every other journey; SafeSearch 1/2 searches intentionally return nothing from this plugin.
- This is a deliberate skip, not an error: the SearXNG response must be 200 with empty results, not a failure state.
