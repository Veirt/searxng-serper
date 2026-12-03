# Verification shim for searxng-serper (loaded via PYTHONPATH, never edits
# plugin files). Narrows the fake-Serper boundary to a single seam: after
# searxng_serper.serper executes, override its BASE_URL module attribute and
# nothing else.
from __future__ import annotations

import os
import sys

_TARGET_MODULE = "searxng_serper.serper"
_FAKE_BASE_URL = os.environ.get("FAKE_SERPER_BASE_URL", "").strip()


class _BaseUrlRewriteLoader:
    """Run the real exec_module, then override module.BASE_URL only."""

    def __init__(self, inner: object, fake_base: str) -> None:
        self._inner = inner
        self._fake_base = fake_base

    def __getattr__(self, name: str):
        return getattr(self._inner, name)

    def create_module(self, spec: object):
        return self._inner.create_module(spec)

    def exec_module(self, module: object) -> None:
        self._inner.exec_module(module)
        module.BASE_URL = self._fake_base
        sys.stderr.write(
            f"[verify-searxng-serper] shim overrode {module.__name__}.BASE_URL"
            f" -> {self._fake_base}\n"
        )
        sys.stderr.flush()


class _BaseUrlFinder:
    """Meta-path finder that wraps only the target module's loader."""

    def find_spec(self, fullname: str, path: object = None, target: object = None):
        if fullname != _TARGET_MODULE:
            return None
        for finder in sys.meta_path:
            if finder is self:
                continue
            found = getattr(finder, "find_spec", None)
            if found is None:
                continue
            spec = found(fullname, path, target)
            if spec is not None and getattr(spec, "loader", None) is not None:
                spec.loader = _BaseUrlRewriteLoader(spec.loader, _FAKE_BASE_URL)
                return spec
        return None


if _FAKE_BASE_URL:
    sys.meta_path.insert(0, _BaseUrlFinder())
