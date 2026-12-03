# Key Failover, Cooldown & Recovery

Verifies the documented key-pool semantics with fake keys: a key rejected with
401/403 (auth) or 429 (rate limit) falls back to the next key in the ring, and
rejected keys are strictly skipped while cooling.

## Sub-features

- First search on a fresh ring tries keys in pool order until one succeeds: `fake-key-403-invalid` (403) -> `fake-key-429-exhausted` (429) -> `fake-key-good` (200).
- While a key is cooling, subsequent searches never send it: rate-limited keys for `serper.key_cooldown` seconds (default 60, harness uses 10), auth-rejected keys for ~1 hour.
- The search still returns results served by the healthy key in every scenario.

## How to get to it (user POV)

An operator lists several Serper keys in `serper.api_keys`. When one key runs
out of quota or is revoked, searches keep working on the remaining keys
without operator intervention, and exhausted keys are not retried until their
cooldown lapses.

## Driving it with the Docker + fake-Serper harness

```bash
# 1. fresh-ring failover: wire shows 403-key -> 429-key -> 200-key in order
curl -kfsS "${BASE_URL}/search?q=probe-failover-p1&categories=general&format=json" \
  -o "${ARTIFACTS_DIR}/web-search-p1.json"
# 2. immediate second search: cooling keys strictly skipped, only the healthy key dialed
curl -kfsS "${BASE_URL}/search?q=probe-pageno2&categories=general&pageno=2&format=json" \
  -o "${ARTIFACTS_DIR}/web-search-p2.json"
# 3. ground truth for keys, statuses, and bodies
curl -kfsS "${FAKE_URL}/__requests" -o "${ARTIFACTS_DIR}/fake-server-requests.json"
```

Cooldown *expiry* (a key rejoining the ring after `key_cooldown` seconds) is
covered by clock-driven `KeyRing` unit tests in `tests/`, not by the container
harness: the container journeys prove failover and strict skip on real HTTP,
and no wall-clock sleep is spent waiting for a cooldown to lapse.

## Gotchas

- The pool order in `settings.yml` is the ring order; the first search must show the 403 -> 429 -> 200 sequence exactly.
- Auth rejections cool a key down for ~1 hour, rate-limit rejections for `serper.key_cooldown` seconds; the harness asserts skip-while-cooling, not expiry timing.
- All keys are fake; the fake server returns 401 for unknown keys so a misconfigured pool surfaces as visible failures.
