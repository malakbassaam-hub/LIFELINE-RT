"""Bridge from the LIFELINE engine to the QNX real-time layer (stdlib only: ctypes).

When LIFELINE_QNX=1 and libllclient.so loads, the engine:
  * sends a heartbeat to the governor every 200 ms (a hung engine is killed and restarted),
  * brackets each mutating request with a declared time budget (deadline accounting),
  * journals every state-changing action to the bus, a separate process, and on start-up
    replays that journal and verifies the replayed hash-chained ledger head against the
    head the bus recorded before the crash.
Without QNX the engine runs exactly as before (NullRT); nothing here changes engine logic.
"""
from __future__ import annotations
import contextlib, ctypes, json, os, threading, time

# Declared budgets (microseconds) per mutating endpoint. The governor flags overruns while a stage is still
# running and counts misses; they do not change engine results.
BUDGETS_US = {"/api/step": 400_000, "/api/plan": 250_000, "/api/replan": 250_000, "/api/decide": 100_000,
              "/api/control": 250_000, "/api/advance": 250_000, "/api/briefing": 3_000_000, "/api/reset": 100_000}
MUTATING = set(BUDGETS_US)
HEARTBEAT_S = 0.2


class NullRT:
    available = False

    def __init__(self, reason="LIFELINE_QNX is not set."):
        self.reason = reason
        self.last_replay = None

    def stage(self, path):
        return contextlib.nullcontext()

    def record(self, sid, path, body, head):
        pass

    def journal_load(self):
        return []

    def start(self):
        pass

    def status(self):
        return {"enabled": False, "reason": self.reason}

    def kill(self, service):
        return -1

    def events(self):
        return {"enabled": False, "reason": self.reason, "events": []}

    def resilience(self):
        return {"enabled": False, "reason": self.reason, "platform": None, "services": {},
                "timeline": {"events": []}, "recoveries": [], "fault_injection": {"enabled": False}}


class RT:
    available = True

    def __init__(self, libpath):
        self.lib = ctypes.CDLL(libpath)
        L = self.lib
        c_u64 = ctypes.c_uint64
        L.llc_connect.restype = ctypes.c_int
        L.llc_heartbeat.argtypes = [c_u64]
        L.llc_stage_begin.argtypes = [ctypes.c_char_p, c_u64, ctypes.POINTER(c_u64)]
        L.llc_stage_end.argtypes = [c_u64, ctypes.POINTER(c_u64), ctypes.POINTER(ctypes.c_int)]
        L.llc_journal_append.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_char_p,
                                         ctypes.c_int, ctypes.POINTER(c_u64), ctypes.POINTER(ctypes.c_int)]
        L.llc_journal_get.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p,
                                      ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t]
        L.llc_status_json.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        L.llc_sup_kill.argtypes = [ctypes.c_char_p]
        L.llc_sup_events.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        L.llc_sup_events.restype = ctypes.c_int
        L.llc_set_fault_token.argtypes = [ctypes.c_char_p]
        L.llc_service_json.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_size_t]
        L.llc_platform.restype = ctypes.c_char_p
        self.platform = L.llc_platform().decode()
        self.fault_token = os.environ.get("LIFELINE_FAULT_TOKEN", "")
        L.llc_set_fault_token(self.fault_token.encode())
        self.lock = threading.Lock()
        self.local: list[tuple] = []          # mirror of the bus journal: (sid, path, body, head)
        self.dirty = False
        self.last_replay = None
        self.last_stage = {}
        self.errors = 0
        self.resyncs = 0
        self._hb = None
        self._resync_event = threading.Event()

    # ---------------------------------------------------------------- lifecycle
    def start(self):
        self.lib.llc_connect()
        if self._hb is None:
            self._hb = threading.Thread(target=self._heartbeat, daemon=True, name="ll-heartbeat")
            self._hb.start()
            threading.Thread(target=self._resync_loop, daemon=True, name="ll-resync").start()

    def _heartbeat(self):
        while True:
            try:
                self.lib.llc_heartbeat(os.getpid())
                if self.dirty:
                    self._resync_event.set()
            except Exception:
                self.errors += 1
            time.sleep(HEARTBEAT_S)

    def _resync_loop(self):
        """Rebuild the bus journal without blocking the heartbeat thread."""
        while True:
            self._resync_event.wait()
            self._resync_event.clear()
            try:
                self._resync()
            except Exception:
                self.errors += 1
            if self.dirty:
                time.sleep(0.1)
                self._resync_event.set()


    # ---------------------------------------------------------------- deadlines
    @contextlib.contextmanager
    def stage(self, path):
        tok = ctypes.c_uint64(0)
        name = path.rsplit("/", 1)[-1].encode()
        ok = self.lib.llc_stage_begin(name, BUDGETS_US.get(path, 250_000), ctypes.byref(tok)) == 0
        try:
            yield
        finally:
            if ok:
                el, missed = ctypes.c_uint64(0), ctypes.c_int(0)
                if self.lib.llc_stage_end(tok, ctypes.byref(el), ctypes.byref(missed)) == 0:
                    self.last_stage = {"stage": name.decode(), "elapsed_us": el.value, "missed": bool(missed.value),
                                       "budget_us": BUDGETS_US.get(path)}

    # ---------------------------------------------------------------- journal
    def _send(self, entry, is_reset=False):
        sid, path, body, head = entry
        data = json.dumps({"path": path, "body": body}, separators=(",", ":")).encode()
        count = ctypes.c_int(0)
        rc = self.lib.llc_journal_append(sid.encode(), data, len(data), head.encode(), 1 if is_reset else 0,
                                         None, ctypes.byref(count))
        return rc, count.value

    def record(self, sid, path, body, head):
        is_reset = path == "/api/reset"
        entry = (sid, path, body, head)
        with self.lock:
            if is_reset:
                self.local = [e for e in self.local if e[0] != sid]
            self.local.append(entry)
            if not self.dirty:
                rc, count = self._send(entry, is_reset)
                if rc == 0 and count == len(self.local):
                    return
            self.dirty = True
        self._resync_event.set()


    def _resync(self):
        with self.lock:
            self._resync_locked()

    def _resync_locked(self):
        """Bus restarted or lost entries: clear it and resend the engine's mirror in order."""
        if self.lib.llc_journal_clear() != 0:
            self.dirty = True
            return
        for e in self.local:
            rc, _ = self._send(e, False)
            if rc != 0:
                self.dirty = True
                return
        self.dirty = False
        self.resyncs += 1

    def journal_load(self):
        """Entries stored by the bus, in order. Empty if the bus is unreachable or empty."""
        n = self.lib.llc_journal_count()
        out = []
        if n <= 0:
            return out
        sid, head, data = (ctypes.create_string_buffer(n_) for n_ in (64, 72, 4200))
        for i in range(n):
            ln = self.lib.llc_journal_get(i, sid, 64, head, 72, data, 4200)
            if ln < 0:
                break
            d = json.loads(data.value.decode())
            out.append((sid.value.decode(), d["path"], d["body"], head.value.decode()))
        with self.lock:
            self.local = list(out)
        return out

    # ---------------------------------------------------------------- telemetry
    def status(self):
        buf = ctypes.create_string_buffer(16384)
        self.lib.llc_status_json(buf, 16384)
        try:
            svc = json.loads(buf.value.decode())
        except ValueError:
            svc = {"error": "unparseable status"}
        return {"enabled": True, "platform": self.platform, "services": svc, "engine": {
            "pid": os.getpid(), "journal_mirror": len(self.local), "journal_in_sync": not self.dirty,
            "resyncs": self.resyncs, "last_stage": self.last_stage, "last_replay": self.last_replay,
            "faults_enabled": os.environ.get("LIFELINE_QNX_FAULTS") == "1"}}

    def events(self):
        """Supervisor recovery timeline, fetched from the supervisor's bounded ring."""
        buf = ctypes.create_string_buffer(65536)
        rc = self.lib.llc_sup_events(buf, 65536)
        if rc < 0:
            return {"enabled": True, "error": f"supervisor events unavailable ({rc})", "events": []}
        try:
            out = json.loads(buf.value.decode())
        except ValueError:
            return {"enabled": True, "error": "unparseable supervisor events", "events": []}
        now = time.time()
        for e in out.get("events", []):
            try:
                e["at"] = round(now - float(e.get("age_ms", 0)) / 1000.0, 3)
            except (TypeError, ValueError):
                e["at"] = None
        out["fetched_at"] = now
        return out

    def resilience(self):
        """Single payload for the Resilience Center. Everything is measured or marked unavailable."""
        st = self.status()
        svc = st.get("services") or {}
        ev = self.events()
        sup = svc.get("sup") if isinstance(svc.get("sup"), dict) else {}
        children = sup.get("children") or []
        recoveries = []
        for c in children:
            if not isinstance(c, dict):
                continue
            if int(c.get("restarts", 0)) > 0:
                recoveries.append({
                    "service": c.get("name"), "restarts": c.get("restarts"),
                    "state": c.get("state"),
                    # "verified" means the supervisor observed readiness after the restart.
                    "verified": c.get("state") == "up" and float(c.get("last_recovery_ms", 0)) > 0,
                    "last_recovery_ms": c.get("last_recovery_ms"),
                    "max_recovery_ms": c.get("max_recovery_ms")})
        return {"enabled": True, "platform": self.platform, "fetched_at": time.time(),
                "services": svc, "timeline": ev, "recoveries": recoveries,
                "engine_replay": self.last_replay,
                "fault_injection": {
                    "enabled": os.environ.get("LIFELINE_QNX_FAULTS") == "1",
                    "token_required": True,
                    "services": ["engine", "engine_hang", "bus", "bus_hang", "governor", "governor_hang", "rm"]}}

    def kill(self, service):
        return self.lib.llc_sup_kill(service.encode())


def load():
    if os.environ.get("LIFELINE_QNX") != "1":
        return NullRT()
    path = os.environ.get("LIFELINE_QNX_LIB", "libllclient.so")
    try:
        return RT(path)
    except OSError as e:
        return NullRT(f"cannot load {path}: {e}")
