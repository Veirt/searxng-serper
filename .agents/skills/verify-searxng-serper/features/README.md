# Feature Map: `searxng-serper`

Verification journeys for user-facing behaviors of `searxng-serper`, driven
through SearXNG's real HTTP surface inside `searxng/searxng:latest` with the
fake Serper boundary (`shim/fake_serper.py`) standing in for
`https://google.serper.dev`. Credential-free by construction: the key pool in
`settings.yml` holds obviously-fake keys and the fake server decides per-key
status (200/403/429); `.env` is never read.

| Feature | Summary | Doc |
| --- | --- | --- |
| Plugin loading & registration | `SXNGPlugin` loads from the read-only `src/` mount and registers as `serper` in `/config` | [plugin-loading.md](plugin-loading.md) |
| Web search & 1-based pagination | `general` queries return Serper-backed results; `pageno=2` reaches Serper as `page=2` | [web-search.md](web-search.md) |
| Image search & result fields | `images` queries hit the `/images` backend and map Serper image fields into SearXNG results | [image-search.md](image-search.md) |
| Locale & time-range forwarding | SearXNG locale splits into `hl` (language only) + `gl` (region); `time_range` becomes Google's `tbs` | [locale-and-filters.md](locale-and-filters.md) |
| SafeSearch pass-through | SafeSearch 1/2 still reaches Serper and returns results (general + images); the wire body matches a SafeSearch-0 baseline apart from `q` and carries no SafeSearch provider parameter | [safesearch-forwarding.md](safesearch-forwarding.md) |
| Key failover, cooldown & recovery | 403/429 keys fall back to a healthy key; cooling keys are strictly skipped until their cooldown expires, then retried | [key-rotation-and-errors.md](key-rotation-and-errors.md) |

Each journey runs inside `scripts/drive.sh <run-id>`; the expected wire values
are encoded in `scripts/drive_checks.py` and every scenario saves its raw
evidence under `.artifacts/verify-searxng-serper/<run-id>/`.
