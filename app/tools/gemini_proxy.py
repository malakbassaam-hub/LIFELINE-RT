"""Minimal loopback transport for Gemini REST from the QNX guest.

The QNX Python runtime cannot complete the public TLS route in this QEMU image.
This proxy forwards the exact request/response bytes to the official endpoint and
injects the credential on the host. It does not synthesize or transform model
output. The guest never receives the real API key.

Usage:
  GEMINI_API_KEY=... python app/tools/gemini_proxy.py [port]
or set GEMINI_KEY_FILE to a local file containing the key.
Set GEMINI_PROXY_HOST=0.0.0.0 when a QEMU guest must reach the host transport.
The proxy binds to loopback by default.
"""
from __future__ import annotations
import json, os, sys, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = "https://generativelanguage.googleapis.com"
KEY_FILE = os.environ.get("GEMINI_KEY_FILE", "")
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8020


def load_key() -> str:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key and KEY_FILE and os.path.exists(KEY_FILE):
        with open(KEY_FILE, "r", encoding="utf-8") as f:
            key = f.read().strip()
    if not key:
        raise SystemExit("GEMINI_API_KEY is not configured")
    return key


KEY = load_key()


class Handler(BaseHTTPRequestHandler):
    server_version = "LifelineGeminiTransport/1.0"

    def log_message(self, fmt, *args):
        return

    def _forward(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        url = UPSTREAM + self.path
        headers = {"x-goog-api-key": KEY, "Content-Type": self.headers.get("Content-Type") or "application/json"}
        req = urllib.request.Request(url, data=body, headers=headers, method=self.command)
        try:
            with urllib.request.urlopen(req, timeout=70) as r:
                payload = r.read()
                status, ctype = r.status, r.headers.get("Content-Type", "application/json")
        except urllib.error.HTTPError as e:
            payload = e.read()
            status, ctype = e.code, e.headers.get("Content-Type", "application/json")
        except Exception as e:
            payload = json.dumps({"error": {"message": f"transport: {type(e).__name__}"}}).encode()
            status, ctype = 502, "application/json"
        print(f"{self.command} {self.path.split('?')[0]} -> {status}", file=sys.stderr, flush=True)
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _forward
    do_POST = _forward


if __name__ == "__main__":
    host = os.environ.get("GEMINI_PROXY_HOST", "127.0.0.1")
    print(f"gemini transport listening on {host}:{PORT} (key hidden)", file=sys.stderr, flush=True)
    ThreadingHTTPServer((host, PORT), Handler).serve_forever()

