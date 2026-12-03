# Plugin Loading & Registration

Verifies that the external plugin package loads inside the stock SearXNG
container from the read-only `src/` mount and registers itself.

## Sub-features

- `searxng_serper` package importable via `PYTHONPATH=/opt/verify-shim:/opt/searxng-serper` with `src/` mounted read-only.
- Plugin registered by dotted path `searxng_serper.plugin.SXNGPlugin` in `settings.yml`.
- `/config` lists the plugin as `{"name": "serper", "enabled": true}`.
- BASE_URL override shim active: one `shim rewrote` line in container logs proves `searxng_serper.serper.BASE_URL` was redirected to the fake server before the plugin ran.

## How to get to it (user POV)

An operator mounts the plugin (or installs it via pip) and enables it under
`plugins:` in `settings.yml`; after restart the plugin shows up in
`/config` and Serper-backed results appear in searches.

## Driving it with the Docker + fake-Serper harness

```bash
.agents/skills/verify-searxng-serper/scripts/launch.sh    # prints RUN_ID etc.
.agents/skills/verify-searxng-serper/scripts/doctor.sh "${RUN_ID}"
curl -fsS "${BASE_URL}/config" | python3 -m json.tool | grep -A3 serper
```

`launch.sh` does not stop at an open port: it polls `/healthz` and requires
`serper: enabled=true` in `/config` before declaring readiness.

## Gotchas

- If `/config` lacks the plugin, check container logs for
  `ModuleNotFoundError: No module named 'searxng_serper'` (mount/PYTHONPATH
  problem) or `Serper plugin disabled` (settings `serper:` block failed
  validation, e.g. empty key pool).
- The plugin validates the `serper:` settings block at init; an invalid block
  disables the plugin silently (warning only) rather than crashing SearXNG.
