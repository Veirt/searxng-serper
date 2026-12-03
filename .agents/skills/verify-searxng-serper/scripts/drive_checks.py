#!/usr/bin/env python3
"""Assertions for the searxng-serper verification run.

Reads the evidence captured by drive.sh from the run's artifacts directory and
verifies the documented plugin behavior through two surfaces:

  1. SearXNG's public HTTP surface (saved /search JSON and HTML responses).
  2. The fake Serper wire log (every request the plugin actually sent:
     path, X-API-KEY, status, JSON body).

Expected wire values are the documented plugin contract plus the fake server's
canned constants (shim/fake_serper.py) — never values derived from the code
under test.

Usage: drive_checks.py <artifacts-dir>; exits non-zero on any failure.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# Keys the harness's settings.yml configures, in ring order.
RING_ORDER = ("fake-key-403-invalid", "fake-key-429-exhausted", "fake-key-good")
# Diagnostic paths the fake server serves alongside the plugin's backends.
ALLOWED_WIRE_PATHS = ("/search", "/images", "/__healthz")

failures: list[str] = []
checks = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if ok:
        print(f"PASS: {label}")
    else:
        suffix = f" ({detail})" if detail else ""
        print(f"FAIL: {label}{suffix}")
        failures.append(label)


def main() -> int:
    artifacts = Path(sys.argv[1])
    log = json.loads((artifacts / "fake-server-requests.json").read_text(encoding="utf-8"))
    wire = [e for e in log.get("requests", []) if e.get("path") in ("/search", "/images")]

    # --- S0: plugin registration -------------------------------------------
    config = json.loads((artifacts / "config.json").read_text(encoding="utf-8"))
    plugins = {p.get("name"): p.get("enabled") for p in config.get("plugins", [])}
    check("/config lists serper plugin enabled", plugins.get("serper") is True, str(plugins))

    # --- S1: first web search: fresh ring, failover 403 -> 429 -> good ------
    p1 = json.loads((artifacts / "web-search-p1.json").read_text(encoding="utf-8"))
    p1_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-failover-p1"]
    check(
        "first search fails over through the whole ring in order (403 -> 429 -> 200)",
        [(e["key"], e["status"]) for e in p1_wire]
        == [("fake-key-403-invalid", 403), ("fake-key-429-exhausted", 429), ("fake-key-good", 200)],
        str([(e["key"], e["status"]) for e in p1_wire]),
    )
    check(
        "first search's successful request omits hl/gl when serper.language/country are unset",
        p1_wire
        and all(
            "hl" not in (e.get("body") or {}) and "gl" not in (e.get("body") or {}) for e in p1_wire
        ),
        str([e.get("body") for e in p1_wire]),
    )
    results = p1.get("results", [])
    check(
        "failover search returned results with fake-serper canned content",
        len(results) >= 3
        and all(
            str(r.get("url", "")).startswith("https://fake-serper.test/web/1/")
            and str(r.get("title", "")).startswith("fake-serper web result")
            for r in results
        ),
        f"got {len(results)} results",
    )

    # --- S2: pagination while failed keys are cooling ------------------------
    p2 = json.loads((artifacts / "web-search-p2.json").read_text(encoding="utf-8"))
    p2_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-pageno2"]
    check(
        "pageno=2 reaches Serper as page=2 on the healthy key only (cooling keys strictly skipped)",
        len(p2_wire) >= 1
        and all(e["key"] == "fake-key-good" and e["status"] == 200 for e in p2_wire)
        and all((e.get("body") or {}).get("page") == 2 for e in p2_wire),
        str([(e["key"], e["status"]) for e in p2_wire]),
    )
    check(
        "page-2 results show page-2 canned content",
        all(
            str(r.get("url", "")).startswith("https://fake-serper.test/web/2/")
            and "page 2" in str(r.get("title", ""))
            for r in p2.get("results", [])
        )
        and len(p2.get("results", [])) >= 3,
        str(p2.get("results", [{}])[0]),
    )

    # --- S4: image search ----------------------------------------------------
    images = json.loads((artifacts / "image-search.json").read_text(encoding="utf-8"))
    img_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-images"]
    check(
        "images category hit the fake Serper /images endpoint with a 200",
        bool(img_wire) and all(e["path"] == "/images" and e["status"] == 200 for e in img_wire),
        str([(e["path"], e["status"]) for e in img_wire]),
    )
    expected_images = (
        (
            "https://fake-serper.test/img/1/0.jpg",
            "https://fake-serper.test/thumb/1/0.jpg",
            "800 x 600",
        ),
        (
            "https://fake-serper.test/img/1/1.jpg",
            "https://fake-serper.test/thumb/1/1.jpg",
            "1024 x 768",
        ),
        (
            "https://fake-serper.test/img/1/2.jpg",
            "https://fake-serper.test/thumb/1/2.jpg",
            "512 x 384",
        ),
    )
    check(
        "image results map Serper image fields (img_src, thumbnail_src, resolution, source, url)",
        len(images.get("results", [])) >= 3
        and all(
            r.get("img_src") == exp_img
            and r.get("thumbnail_src") == exp_thumb
            and r.get("resolution") == exp_res
            and r.get("source") == "fake-serper source"
            and str(r.get("url", "")).startswith("https://fake-serper.test/page/1/")
            for r, (exp_img, exp_thumb, exp_res) in zip(
                images.get("results", []), expected_images, strict=False
            )
        ),
        str(images.get("results", [{}])[0]),
    )

    # --- S5: locale split ----------------------------------------------------
    dech_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-locale-dech"]
    check(
        "language=de-CH forwarded as hl=de (language only) + gl=ch (region)",
        bool(dech_wire)
        and all(
            (e.get("body") or {}).get("hl") == "de" and (e.get("body") or {}).get("gl") == "ch"
            for e in dech_wire
        ),
        str(dech_wire),
    )
    frfr_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-locale-frfr"]
    check(
        "language=fr-FR forwarded as hl=fr + gl=fr",
        bool(frfr_wire)
        and all(
            (e.get("body") or {}).get("hl") == "fr" and (e.get("body") or {}).get("gl") == "fr"
            for e in frfr_wire
        ),
        str(frfr_wire),
    )

    # --- S6: time_range -> tbs ----------------------------------------------
    month_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-tbs-month"]
    check(
        "time_range=month forwarded as tbs=qdr:m",
        bool(month_wire) and all((e.get("body") or {}).get("tbs") == "qdr:m" for e in month_wire),
        str([(e.get("body") or {}).get("tbs") for e in month_wire]),
    )
    day_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-tbs-day"]
    check(
        "time_range=day forwarded as tbs=qdr:d",
        bool(day_wire) and all((e.get("body") or {}).get("tbs") == "qdr:d" for e in day_wire),
        str([(e.get("body") or {}).get("tbs") for e in day_wire]),
    )

    # --- S7: default search (lang=all) sends no hl/gl ------------------------
    html_wire = [e for e in wire if (e.get("body") or {}).get("q") == "probe-html"]
    check(
        "default search sends neither hl nor gl when serper.language/country are unset",
        bool(html_wire)
        and all(
            "hl" not in (e.get("body") or {}) and "gl" not in (e.get("body") or {})
            for e in html_wire
        ),
        str(sorted((e.get("body") or {}).keys()) for e in html_wire),
    )

    # --- S8: SafeSearch 1/2 still reaches Serper (no gating, no provider param)
    def baseline_body(query: str) -> dict[str, object] | None:
        """Successful baseline wire body for a query of the same category."""
        for entry in wire:
            body = entry.get("body") or {}
            if entry.get("status") == 200 and body.get("q") == query:
                return dict(body)
        return None

    # Both categories at both filtered levels; the baseline body is a real
    # unfiltered request of the same category (default page/locale/filters).
    safesearch_scenarios = (
        ("general", 1),
        ("general", 2),
        ("images", 1),
        ("images", 2),
    )
    for category, level in safesearch_scenarios:
        is_images = category == "images"
        prefix = "safesearch-images" if is_images else "safesearch"
        query = f"probe-{prefix}-{level}"
        expected_path = "/images" if is_images else "/search"
        baseline_query = "probe-images" if is_images else "probe-html"
        expected = baseline_body(baseline_query)
        if expected is not None:
            expected["q"] = query

        safe = json.loads((artifacts / f"{prefix}-{level}.json").read_text(encoding="utf-8"))
        entries = [e for e in wire if (e.get("body") or {}).get("q") == query]
        successful = [e for e in entries if e.get("status") == 200]
        results = safe.get("results", [])
        serper_results = (
            all(
                str(r.get("img_src", "")).startswith("https://fake-serper.test/img/1/")
                and str(r.get("url", "")).startswith("https://fake-serper.test/page/1/")
                for r in results
            )
            if is_images
            else all(
                str(r.get("url", "")).startswith("https://fake-serper.test/web/1/") for r in results
            )
        )
        check(
            f"SafeSearch {level} ({category}) reaches Serper's {expected_path} and returns results",
            bool(successful)
            and all(e["path"] == expected_path for e in successful)
            and bool(results)
            and serper_results,
            f"wire={[(e['path'], e['key'], e['status']) for e in entries]} results={len(results)}",
        )
        check(
            f"SafeSearch {level} ({category}) wire body equals baseline apart from q"
            " (no invented SafeSearch provider parameter)",
            expected is not None
            and bool(entries)
            and all((e.get("body") or {}) == expected for e in entries),
            f"expected={expected} got={[e.get('body') for e in entries]}",
        )

    # --- S8: HTML rendering --------------------------------------------------
    html = (artifacts / "web-search.html").read_text(encoding="utf-8")
    check("HTML search renders fake-serper results", "fake-serper web result" in html)

    # --- Wire hygiene ----------------------------------------------------------
    check(
        "every plugin wire request used a configured fake key",
        all(e["key"] in RING_ORDER for e in wire),
        str(sorted({e["key"] for e in wire})),
    )
    check(
        "wire log only contains plugin backends (/search, /images)",
        all(e["path"] in ("/search", "/images") for e in wire),
        str(sorted({e["path"] for e in wire})),
    )

    print(f"\n{checks - len(failures)}/{checks} checks passed.")
    if failures:
        print("FAILED checks:")
        for label in failures:
            print(f"  - {label}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
