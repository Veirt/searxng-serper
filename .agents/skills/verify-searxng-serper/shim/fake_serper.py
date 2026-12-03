"""Fake Serper HTTP server for credential-free verification of searxng-serper.

Runs INSIDE the searxng container (loopback only) and emulates the parts of
https://google.serper.dev the plugin uses: POST /search and POST /images with
the X-API-KEY header. Per-key behavior (200/403/429) comes from
FAKE_SERPER_KEY_STATUS (JSON object: key -> status); unknown keys get 401 so
misconfigurations surface instead of silently succeeding.

Control surface (never touched by the plugin):
  GET  /__healthz   -> "OK" when this server is up
  GET  /__requests  -> {"count": N, "requests": [record, ...]} (full wire log)
  POST /__reset     -> clears the wire log
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("FAKE_SERPER_PORT", "9700"))
TLS_CERT = os.environ.get("FAKE_SERPER_TLS_CERT", "")
TLS_KEY = os.environ.get("FAKE_SERPER_TLS_KEY", "")
_DEFAULT_KEY_STATUS = {
    "fake-key-403-invalid": 403,
    "fake-key-429-exhausted": 429,
    "fake-key-good": 200,
}
_raw_key_status = os.environ.get("FAKE_SERPER_KEY_STATUS", "").strip()
KEY_STATUS: dict[str, int] = json.loads(_raw_key_status) if _raw_key_status else _DEFAULT_KEY_STATUS

_LOG_LOCK = threading.Lock()
_LOG: list[dict[str, object]] = []

_IMAGE_SIZES = ((800, 600), (1024, 768), (512, 384))


def _record(method: str, path: str, key: str, status: int, body: object) -> None:
    entry: dict[str, object] = {
        "ts_ms": int(time.time() * 1000),
        "method": method,
        "path": path,
        "key": key,
        "status": status,
    }
    if body is not None:
        entry["body"] = body
    with _LOG_LOCK:
        _LOG.append(entry)


def _canned_web_response(body: dict[str, object]) -> dict[str, object]:
    query = str(body.get("q", ""))
    page = body.get("page", "?")
    hl = body.get("hl", "-")
    gl = body.get("gl", "-")
    tbs = body.get("tbs", "-")
    organic = []
    for i in range(3):
        organic.append(
            {
                "title": f"fake-serper web result {i} page {page}: {query}",
                "link": f"https://fake-serper.test/web/{page}/{i}",
                "snippet": f"fake snippet for {query} page {page} (hl={hl} gl={gl} tbs={tbs})",
                "date": f"fake date {i}",
                "position": i + 1,
            }
        )
    return {
        "searchParameters": {**body, "type": "search", "engine": "google"},
        "organic": organic,
        "credits": 1,
    }


def _canned_images_response(body: dict[str, object]) -> dict[str, object]:
    query = str(body.get("q", ""))
    page = body.get("page", "?")
    images = []
    for i, (width, height) in enumerate(_IMAGE_SIZES):
        images.append(
            {
                "title": f"fake-serper image {i} page {page}: {query}",
                "imageUrl": f"https://fake-serper.test/img/{page}/{i}.jpg",
                "imageWidth": width,
                "imageHeight": height,
                "thumbnailUrl": f"https://fake-serper.test/thumb/{page}/{i}.jpg",
                "thumbnailWidth": width // 4,
                "thumbnailHeight": height // 4,
                "source": "fake-serper source",
                "domain": "fake-serper.test",
                "link": f"https://fake-serper.test/page/{page}/{i}",
                "googleUrl": f"https://fake-serper.test/google-imgres/{page}/{i}",
                "position": i + 1,
            }
        )
    return {
        "searchParameters": {**body, "type": "images", "engine": "google"},
        "images": images,
        "credits": 1,
    }


class _Handler(BaseHTTPRequestHandler):
    server_version = "FakeSerper/1.0"

    def _send_json(self, status: int, payload: object) -> None:
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _send_text(self, status: int, text: str) -> None:
        data = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/__healthz":
            self._send_text(200, "OK")
        elif self.path == "/__requests":
            with _LOG_LOCK:
                self._send_json(200, {"count": len(_LOG), "requests": list(_LOG)})
        else:
            self._send_json(404, {"error": f"unknown path {self.path}"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8")) if raw else None
        except (ValueError, UnicodeDecodeError):
            body = None

        if self.path == "/__reset":
            with _LOG_LOCK:
                _LOG.clear()
            self._send_json(200, {"reset": True})
            return

        key = self.headers.get("X-API-KEY", "")
        if self.path not in ("/search", "/images"):
            _record(self.command, self.path, key, 404, body)
            self._send_json(404, {"error": f"unknown path {self.path}"})
            return

        status = KEY_STATUS.get(key, 401)
        _record(self.command, self.path, key, status, body)
        if status != 200:
            self._send_json(status, {"message": f"fake Serper rejects key (status={status})"})
            return
        if not isinstance(body, dict):
            self._send_json(400, {"message": "fake Serper expects a JSON object body"})
            return
        if self.path == "/search":
            self._send_json(200, _canned_web_response(body))
        else:
            self._send_json(200, _canned_images_response(body))

    def log_message(self, fmt: str, *args: object) -> None:  # silence stderr spam
        return


def main() -> None:
    # Bind all interfaces: the plugin reaches it via container loopback, the
    # host via the published loopback-only port (docker maps to the container
    # IP, not its 127.0.0.1).
    server = ThreadingHTTPServer(("0.0.0.0", PORT), _Handler)
    if TLS_CERT and TLS_KEY:
        import ssl

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(TLS_CERT, TLS_KEY)
        server.socket = context.wrap_socket(server.socket, server_side=True)
    sys.stderr.write(
        f"[fake-serper] listening on 0.0.0.0:{PORT} (tls={bool(TLS_CERT and TLS_KEY)})\n"
    )
    sys.stderr.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
