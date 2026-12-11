"""Zero-dependency HTTP server: JSON API + static web UI. One isolated Session per browser."""
from __future__ import annotations
import errno, hmac, json, os, re, sys, threading, time, traceback
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse
from . import __version__
from .pipeline import Session, SessionError, default_extractor
from . import qnxrt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json", ".svg": "image/svg+xml"}
MAX_SESSIONS, TTL = 200, 2 * 3600
SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
FAULT_SERVICES = ("engine", "engine_hang", "bus", "bus_hang", "governor", "governor_hang", "rm")
FAULT_LAST = {}
FAULT_LOCK = threading.Lock()


class Store:
    def __init__(self):
        self.lock, self.items = threading.Lock(), {}

    def get(self, sid: str) -> tuple:
        sid = (sid or "default")[:64]
        with self.lock:
            now = time.time()
            for k in [k for k, (_, t, _) in self.items.items() if now - t > TTL]:
                del self.items[k]
            if sid not in self.items:
                if len(self.items) >= MAX_SESSIONS:
                    del self.items[min(self.items, key=lambda k: self.items[k][1])]
                self.items[sid] = (Session(extractor=default_extractor()), now, threading.Lock())
            s, _, lk = self.items[sid]
            self.items[sid] = (s, now, lk)
            return s, lk


STORE = Store()
RT = qnxrt.load()


class Handler(BaseHTTPRequestHandler):
    server_version = "Lifeline/" + __version__

    def log_message(self, fmt, *a):
        if os.environ.get("LIFELINE_LOG"):
            super().log_message(fmt, *a)

    def _send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                         "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                         "frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = urlparse(self.path).path
        if path.startswith("/api/"):
            return self._api("GET", path, {})
        name = "index.html" if path == "/" else path.lstrip("/")
        full = os.path.normpath(os.path.join(WEB, name))
        if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
            return self._send(404, {"error": "not found"})
        with open(full, "rb") as f:
            self._send(200, f.read(), TYPES.get(os.path.splitext(full)[1], "application/octet-stream"))

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 20000:
            return self._send(413, {"error": "request too large"})
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._send(400, {"error": "body must be a JSON object"})
        self._api("POST", urlparse(self.path).path, body)

    def _api(self, method, path, body):
        sid = (self.headers.get("X-Session") or "default").strip()
        if not SESSION_RE.fullmatch(sid):
            return self._send(400, {"error": "invalid session id"})
        sess, lock = STORE.get(sid)
        try:
            if method == "GET" and path == "/api/qnx":
                return self._send(200, RT.status())
            if method == "GET" and path == "/api/resilience":
                return self._send(200, RT.resilience())
            if method == "POST" and path == "/api/qnx/fault":
                return self._fault(body)
            with lock:
                if method == "POST" and path in qnxrt.MUTATING:
                    with RT.stage(path):
                        out = self._route(method, path, body, sess)
                    if out is not None:
                        RT.record(sid, path, body, sess.ledger.entries[-1]["hash"])
                else:
                    out = self._route(method, path, body, sess)
            if out is None:
                return self._send(404, {"error": "unknown endpoint"})
            self._send(200, out)
        except SessionError as e:
            self._send(400, {"error": str(e)})
        except (KeyError, ValueError, TypeError) as e:
            self._send(400, {"error": f"bad request: {e}"})
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "internal error"})

    def _fault(self, body):
        """Authenticated demo fault injection. No token, no signal; 2 s per-service cooldown."""
        svc = str(body.get("service", ""))
        if not RT.available or os.environ.get("LIFELINE_QNX_FAULTS") != "1":
            return self._send(403, {"error": "fault injection is disabled"})
        expected = os.environ.get("LIFELINE_FAULT_TOKEN", "")
        offered = self.headers.get("X-Fault-Token") or str(body.get("token", ""))
        if not expected or not offered or not hmac.compare_digest(expected, offered):
            return self._send(403, {"error": "fault token required"})
        if svc not in FAULT_SERVICES:
            return self._send(400, {"error": "unknown service"})
        now = time.monotonic()
        with FAULT_LOCK:
            if now - FAULT_LAST.get(svc, 0.0) < 2.0:
                return self._send(429, {"error": "fault cooldown active for this service"})
            FAULT_LAST[svc] = now
        rc = RT.kill(svc)
        if rc < 0:
            code = 403 if -rc in (errno.EACCES, errno.EPERM) else 502
            return self._send(code, {"error": f"supervisor rejected fault: {os.strerror(-rc)}", "rc": rc})
        self._send(200, {"ok": True, "service": svc, "accepted_by": "supervisor"})

    def _route(self, method, path, b, s: Session):
        return apply(method, path, b, s)


def apply(method, path, b, s: Session):
    if method == "GET":
        if path == "/api/state":
            return s.snapshot()
        if path == "/api/health":
            return {"ok": True, "version": __version__, "extractor": s.extractor.name, "synthetic_data": True,
                    "llm_configured": bool(getattr(s.extractor, "configured", False)),
                    "model": getattr(s.extractor, "model", None)}
        if path == "/api/benchmark":
            p = os.path.join(ROOT, "reports", "benchmark.json")
            return json.load(open(p)) if os.path.exists(p) else {"available": False}
        return None
    acts = {"/api/step": lambda: s.step(), "/api/plan": lambda: s.propose(), "/api/replan": lambda: s.replan(),
            "/api/reset": lambda: s.reset(), "/api/decide": lambda: s.decide(b["action"], b.get("note", ""), bool(b.get("acknowledge"))),
            "/api/briefing": lambda: s.briefing(bool(b.get("llm"))), "/api/advance": lambda: s.advance(int(b.get("minutes", 30))), "/api/control": lambda: s.control(b["kind"], b)}
    if path not in acts and path != "/api/asof":
        return None
    if path == "/api/asof":
        return s.as_of(int(b.get("t", s.now)))
    acts[path]()
    return s.snapshot()


def replay_journal():
    """Rebuild every session from the bus journal after a crash and verify each ledger head. Returns a report."""
    t0 = time.perf_counter()
    entries = RT.journal_load()
    heads, mismatches = {}, []
    for sid, path, body, head in entries:
        sess, lock = STORE.get(sid)
        body = dict(body)
        if path == "/api/briefing":
            body["llm"] = False          # never re-query a language model while recovering
        try:
            with lock:
                apply("POST", path, body, sess)
        except Exception as e:           # a failing replay step is reported, never hidden
            mismatches.append({"sid": sid, "path": path, "error": str(e)[:120]})
        heads[sid] = head
    for sid, head in heads.items():
        sess, _ = STORE.get(sid)
        got = sess.ledger.entries[-1]["hash"]
        if got != head:
            mismatches.append({"sid": sid, "expected": head[:16], "got": got[:16]})
    rep = {"entries": len(entries), "sessions": len(heads), "verified": not mismatches and bool(entries),
           "mismatches": mismatches, "ms": round((time.perf_counter() - t0) * 1000, 1), "at": time.time()}
    RT.last_replay = rep if entries else None
    return rep


def main():
    host, port = os.environ.get("HOST", "127.0.0.1"), int(os.environ.get("PORT", "8000"))
    print(f"engine: start pid={os.getpid()} port={port} rt={RT.available}", file=sys.stderr, flush=True)
    if RT.available:
        RT.start()
        print("engine: rt started", file=sys.stderr, flush=True)
        rep = replay_journal()
        print(f"engine: replay entries={rep['entries']} verified={rep['verified']}", file=sys.stderr, flush=True)
        if rep["entries"]:
            print(f"QNX recovery: replayed {rep['entries']} journal entries for {rep['sessions']} session(s) in {rep['ms']} ms; "
                  f"ledger heads {'VERIFIED' if rep['verified'] else 'MISMATCH ' + str(rep['mismatches'])}", flush=True)
    srv = ThreadingHTTPServer((host, port), Handler)
    print(f"LIFELINE {__version__} on http://{host}:{port}  (synthetic data, decision-support prototype)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
