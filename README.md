# searxng-serper

An external [SearXNG](https://docs.searxng.org/) plugin that fetches Google web
and image results from [Serper](https://serper.dev/). Useful when a SearXNG
instance cannot scrape Google directly because of IP blocks or CAPTCHAs.

The plugin routes the `images` category to Serper's image backend and other
categories to its web backend. Pagination and locale hints are passed through
where the provider supports them.

## Installation

Install from a local checkout into the Python environment running SearXNG:

```bash
pip install .
```

In a Docker image, use `src/` as the build context so local credentials stay out
of the build (`docker build -f Dockerfile src/`):

```dockerfile
FROM searxng/searxng:latest
COPY searxng_serper/ /opt/searxng-serper/searxng_serper/
ENV PYTHONPATH=/opt/searxng-serper
```

To use the plugin without rebuilding a SearXNG container image, copy
`src/searxng_serper/` into a mounted directory such as
`/etc/searxng/searxng_serper/` and set `PYTHONPATH=/etc/searxng`. Do not place
this package inside `searx/engines`.

## Configuration

Enable the plugin under `plugins:` and put Serper options under a top-level
`serper:` block in `settings.yml`:

```yaml
use_default_settings: true

plugins:
  searxng_serper.plugin.SXNGPlugin:
    active: true

serper:
  api_key: "YOUR_SERPER_API_KEY_HERE"
  backend: auto
  timeout: 10.0
  # language: "en"
  # country: "us"
```

If you already have a `plugins:` block, add the Serper entry to it. SearXNG replaces
its default plugin list when you supply this block, so include any default plugins
you want to keep. See [example-settings.yml](example-settings.yml) for an example.

| Option | Default | Description |
| --- | --- | --- |
| `serper.api_key` | none | Serper API key. |
| `SERPER_API_KEY` | none | Environment variable fallback for the Serper API key. |
| `serper.backend` | `auto` | `auto`, `search`, or `images`. |
| `serper.timeout` | `10.0` | Total time budget in seconds for the entire request to Serper. |
| `serper.language` | `""` | Fallback language code when the query language is `all` or `auto`. |
| `serper.country` | `""` | Fallback two-letter ISO country code when the query locale has no region. |

`language` and `country` are forwarded to Serper as `hl` and `gl` hints when the
query provides them. Pagination and time range are forwarded as well. Exact
ranking and filter behavior still depends on the provider.

Serper does not document a SafeSearch parameter for these endpoints, and its
filtering has not been verified. When SearXNG's safe-search level is moderate or
strict, the plugin returns no Serper results for that query instead of returning
potentially unfiltered results. With safe search off, results are returned
normally.

The plugin uses SearXNG’s outgoing network configuration. Its transport can
retry connection failures according to SearXNG’s own policy.

Restart SearXNG after changing `settings.yml` or updating the package.

## Development

```bash
uv sync --frozen
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest -v
```

## License

AGPL-3.0-or-later. See [LICENSE](LICENSE).
