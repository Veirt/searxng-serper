---
name: verify-searxng-serper
description: "Verify searxng-serper inside a fresh searxng/searxng:latest Docker container against a fake Serper HTTP server: plugin loading, /config, /search JSON + HTML, pagination (1-based pageno -> page), hl/gl locale split, tbs forwarding, key failover/cooldown, image result fields, SafeSearch 1/2 pass-through (results still returned, no provider parameter). Credential-free: fake keys only, no .env, no paid Serper calls."
---

# Verify `searxng-serper`

Live end-to-end harness for the `searxng-serper` external plugin inside the
stock `searxng/searxng:latest` image. The plugin's `BASE_URL`
(`https://google.serper.dev`) is rewritten at import time to a fake Serper
server that runs inside the same container, so no request can reach the real
Serper: `.env` is never read, and the only credentials on the wire are fake
keys served by `shim/fake_serper.py`.

## Launch

```bash
.agents/skills/verify-searxng-serper/scripts/launch.sh
```

- Mounts `src/` read-only at `/opt/searxng-serper` and `shim/` at `/opt/verify-shim`; `PYTHONPATH=/opt/verify-shim:/opt/searxng-serper`.
- Generates `settings.yml` in a scratch dir: built-in engines stripped (`engines.keep_only: []`), `dummy-general`/`dummy-images` category anchors, `plugins: {searxng_serper.plugin.SXNGPlugin: {active: true}}`, `serper:` block with three fake keys (`fake-key-403-invalid`, `fake-key-429-exhausted`, `fake-key-good`), `key_cooldown: 10.0`.
- A per-run CA (`verify-ca.pem`) is mounted into the image's CA store location and `outgoing.verify` points at it, because SearXNG's network layer builds HTTPS-only curl clients; the fake server presents a TLS cert for `127.0.0.1` signed by that CA.
- Starts the fake server inside the container on loopback `9700` (published to the host on a random loopback port) and polls until `/healthz` is `OK` AND `/config` lists `serper` with `enabled: true`.
- Prints `RUN_ID`, `BASE_URL`, `FAKE_URL`, `ARTIFACTS_DIR`, `APP_CONTAINER`; writes them to `${ARTIFACTS_DIR}/run.env`. On readiness failure the container is removed automatically and its logs are printed.

Options: `--pull` (default reuses the local image), `--run-id <id>`, `--key-cooldown <seconds>` (default `10.0`).

## Doctor

```bash
.agents/skills/verify-searxng-serper/scripts/doctor.sh <run-id>
```

Read-only: container running, `/healthz` = `OK`, fake server `/__healthz` = `OK`, `/config` reports `serper` `enabled: true`, no `ModuleNotFoundError` / `Serper plugin disabled` in container logs, and the BASE_URL-override shim line is present.

## Drive

One command runs every mapped feature journey and asserts the documented contract:

```bash
.agents/skills/verify-searxng-serper/scripts/drive.sh <run-id>
```

Journeys, in order (each asserts on SearXNG's HTTP responses AND the fake-Serper wire log):

1. `probe-failover-p1` — first search fails over through the whole key ring (403 -> 429 -> 200) and still returns results.
2. `probe-pageno2` — `pageno=2` forwarded as Serper `page=2` while failed keys are strictly skipped during cooldown.
3. `probe-images` — images category hits the fake `/images` endpoint; results carry `img_src`, `thumbnail_src`, `resolution`, `source`, `url`, `title`.
4. `probe-locale-dech` / `probe-locale-frfr` — `hl` takes the language part only, `gl` takes the region part (`de-CH` -> `hl=de, gl=ch`).
5. `probe-tbs-month` / `probe-tbs-day` — `time_range` forwarded as Google's `tbs` (`qdr:m`, `qdr:d`).
6. `probe-safesearch-1/2` / `probe-safesearch-images-1/2` — SafeSearch 1/2 still reaches Serper at the matching backend and returns results; each wire body equals a same-category SafeSearch-0 baseline apart from `q` (no invented SafeSearch provider parameter).
7. `probe-html` — HTML rendering of Serper results.

Cooldown expiry (a key rejoining the ring) is covered by clock-driven `KeyRing`
unit tests in `tests/`; the container journeys cover failover and strict
skip on real HTTP without wall-clock waits.

Assertions live in `scripts/drive_checks.py`; per-scenario evidence lands in `.artifacts/verify-searxng-serper/<run-id>/` (`config.json`, `web-search-*.json`, `image-search.json`, `locale-*.json`, `timerange-*.json`, `safesearch-*.json`, `safesearch-images-*.json`, `fake-server-requests.json`, `searxng-app.log`).

## Cleanup

```bash
.agents/skills/verify-searxng-serper/scripts/cleanup.sh <run-id>
```

Removes ONLY `verify-sxng-serper-app-<run-id>` and `/tmp/verify-searxng-serper-<run-id>`. Evidence in `.artifacts/verify-searxng-serper/<run-id>/` survives.

## Isolation

One container per run (`verify-sxng-serper-app-<run-id>`), one random loopback port pair per run, one scratch dir per run. Multiple runs can coexist; a run owns nothing outside its container, scratch dir, and artifacts subtree.

## Gotchas

- **SearXNG's network layer is HTTPS-only by default** (`searx.network` initializes curl clients with `enable_http: false`): a plugin-side plain-`http://` upstream fails with curl error "Protocol http is disabled". The fake boundary therefore speaks TLS with a per-run CA that the container trusts via `outgoing.verify`.
- **Key cooldown classes differ**: auth rejections (403) cool down for ~1 hour (`auth_cooldown`), rate limits (429) for `serper.key_cooldown` seconds. Cooldown expiry is covered in the clock-driven tests.
- `hl`/`gl` are omitted from the wire entirely when `serper.language`/`serper.country` are unset; the fallback values apply only when configured.
- SafeSearch 1/2 is passed through, not skipped: the plugin still queries Serper and returns results, and it adds no provider-side SafeSearch parameter (Serper's playground exposes none). The checks prove the wire body equals a same-category SafeSearch-0 baseline apart from `q`, and that other engines/global settings are untouched.
