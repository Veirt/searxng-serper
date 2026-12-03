# Image Search & Result Fields

Verifies that `images`-category searches route to Serper's `/images` backend
and that Serper image fields map into SearXNG image results.

## Sub-features

- Category routing: `backend: auto` resolves the `images` category to Serper's `/images` endpoint (others go to `/search`).
- Field mapping: `imageUrl -> img_src`, `thumbnailUrl -> thumbnail_src`, `imageWidth x imageHeight -> resolution`, `source -> source`, `link -> url`, `title -> title`.

## How to get to it (user POV)

A user opens the Images tab of the SearXNG instance and gets Google image
results served through Serper, each with a clickable source page, image URL,
thumbnail, and resolution.

## Driving it with the Docker + fake-Serper harness

```bash
curl -fsS "${BASE_URL}/search?q=probe-images&categories=images&format=json" \
  -o "${ARTIFACTS_DIR}/image-search.json"
```

The canned `/images` response carries three items with distinct sizes
(800x600, 1024x768, 512x384); the checks assert each result's `img_src`,
`thumbnail_src`, `resolution` (`"800 x 600"` format), `source`, `url`, and
`title` against those canned values, in order.

## Gotchas

- The wire check must see `POST /images` (not `/search`) for this query; a routing regression would return web-shaped results and fail the field checks.
- `resolution` only renders when both dimensions are positive integers upstream; the fake server always provides them.
