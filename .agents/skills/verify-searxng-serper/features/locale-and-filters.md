# Locale & Time-Range Forwarding

Verifies how SearXNG search context maps onto Serper's `hl`, `gl`, and `tbs`
parameters.

## Sub-features

- `hl` carries the language part only (e.g. `de` for `de-CH`), never the full locale tag.
- `gl` carries the region/territory part (e.g. `ch` for `de-CH`).
- When the query language is `all` (SearXNG default) and `serper.language`/`serper.country` are unset, the wire request omits `hl`/`gl` entirely.

## How to get to it (user POV)

A user searching in German (Switzerland) gets Google results as if they had
searched on google.ch with the same language; operators who set
`serper.language`/`serper.country` in `settings.yml` get those values forwarded
whenever the query locale has no region of its own.

## Driving it with the Docker + fake-Serper harness

```bash
curl -kfsS "${BASE_URL}/search?q=probe-locale-dech&categories=general&language=de-CH&format=json" \
  -o "${ARTIFACTS_DIR}/locale-dech.json"
curl -kfsS "${BASE_URL}/search?q=probe-tbs-month&categories=general&time_range=month&format=json" \
  -o "${ARTIFACTS_DIR}/timerange-month.json"
curl -kfsS "${FAKE_URL}/__requests" -o "${ARTIFACTS_DIR}/fake-server-requests.json"
```

Assertions read the wire log bodies (filtered by the probe's unique `q`):

- `language=de-CH` -> wire body `hl=de`, `gl=ch` (distinct strings prove the language/region split).
- `language=fr-FR` -> wire body `hl=fr`, `gl=fr`.
- `time_range=month` -> `tbs=qdr:m`; `time_range=day` -> `tbs=qdr:d`.
- A default search with no locale and no configured fallback sends neither `hl` nor `gl`.

## Gotchas

- The configured `serper.language`/`serper.country` fallbacks only fill gaps: a full locale like `de-CH` overrides them for that search.
- The wire log is the ground truth for what reached Serper; the SearXNG JSON response alone shows only the mapped result content (the canned snippets embed the observed `hl`/`gl`/`tbs` values for quick eyeballing).
