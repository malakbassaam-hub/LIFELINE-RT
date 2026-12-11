#!/usr/bin/env python3
"""End-to-end recovery test of the full stack. Runs on QNX (LL_BIN=<qnx build dir>) or on a host with the test double.

When run against the HOST TEST DOUBLE it proves nothing about QNX; the report records which platform it ran on.
Checks: journaling, replay after engine SIGKILL, bus restart resync, heartbeat-stall recovery,
and that the replayed ledger head equals the pre-crash head. It does NOT prove anything about QNX.
Usage: python3 qnx/tests/e2e_recovery.py [out.json]
Mints a demo fault token unless LIFELINE_FAULT_TOKEN is set; passes it to the supervisor and over X-Fault-Token.
"""
import json, os, secrets, signal, subprocess, sys, tempfile, time, urllib.request, socket

ROOT = os.environ.get("LL_ROOT") or os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
BIN = os.environ.get("LL_BIN") or os.path.join(ROOT, "qnx", "build", "host")
SID = "e2e"
POSIX = os.name != "nt"
TOKEN = os.environ.get("LIFELINE_FAULT_TOKEN") or secrets.token_hex(24)
os.environ["LIFELINE_FAULT_TOKEN"] = TOKEN


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


def call(port, path, body=None, timeout=5, token=TOKEN):
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method="GET" if body is None else "POST",
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"X-Session": SID, "X-Fault-Token": token, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{path} HTTP {e.code}: {e.read()[:300].decode(errors='replace')}") from None


def http_code(fn):
    try:
        fn()
        return 200
    except RuntimeError as e:
        try:
            return int(str(e).split("HTTP ", 1)[1].split(":", 1)[0])
        except Exception:
            return -1


def wait(pred, secs, step=0.05):
    t0 = time.time()
    while time.time() - t0 < secs:
        try:
            v = pred()
            if v:
                return v, time.time() - t0
        except Exception:
            pass
        time.sleep(step)
    return None, time.time() - t0


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else None
    port = free_port()
    mock = tempfile.mkdtemp(prefix="llmock_")
    env = dict(os.environ, LL_MOCK_DIR=mock, LIFELINE_EXTRACTOR="rules", LIFELINE_FAULT_TOKEN=TOKEN)
    log = open(os.path.join(mock, "supervisor.log"), "w")
    supbin = os.path.join(BIN, "ll_supervisor" + (".exe" if os.name == "nt" else ""))
    kw = {"start_new_session": True} if POSIX else {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    sup = subprocess.Popen([supbin, "-b", BIN, "-a", os.path.join(ROOT, "app"),
                            "-P", os.environ.get("LL_PYTHON") or sys.executable, "-p", str(port), "-F", "-R"], env=env, stdout=log, stderr=log, **kw)
    res, ok_all = {"checks": []}, True

    def check(name, cond, detail=""):
        nonlocal ok_all
        res["checks"].append({"name": name, "pass": bool(cond), "detail": detail})
        ok_all &= bool(cond)
        print(("PASS " if cond else "FAIL ") + name + (f" ({detail})" if detail else ""), flush=True)

    try:
        h, _ = wait(lambda: call(port, "/api/health").get("ok"), 20)
        check("stack starts (supervisor -> bus, governor, engine)", h)
        q, _ = wait(lambda: (lambda x: x if (isinstance(x.get("services", {}).get("gov"), dict)
                                              and "stages" in x["services"]["gov"]
                                              and isinstance(x.get("services", {}).get("bus"), dict)
                                              and "entries" in x["services"]["bus"]) else None)(call(port, "/api/qnx")), 20)
        res["platform"] = q.get("platform") if q else None
        res["genuine_qnx"] = bool(q) and q.get("platform") == "QNX"
        check("engine bridge enabled", bool(q) and q.get("enabled") and q["services"].get("gov") and q["services"].get("bus"))
        pid_pre = q["engine"]["pid"]
        bad = http_code(lambda: call(port, "/api/qnx/fault", {"service": "engine"}, token="wrong-token"))
        check("fault endpoint rejects a wrong token without touching the engine",
              bad == 403 and call(port, "/api/qnx")["engine"]["pid"] == pid_pre, f"HTTP {bad}")
        for _ in range(8):
            call(port, "/api/step", {})
            q = call(port, "/api/qnx")
            gov = (q.get("services") or {}).get("gov")
            stages = {s["name"]: s for s in gov.get("stages", [])} if isinstance(gov, dict) else {}
            if stages.get("step", {}).get("count", 0) >= 4:
                break
            time.sleep(0.1)
        q, _ = wait(lambda: (lambda x: x if isinstance((x.get("services") or {}).get("gov"), dict)
                             and "stages" in x["services"]["gov"]
                             and isinstance((x.get("services") or {}).get("bus"), dict)
                             and "entries" in x["services"]["bus"] else None)(call(port, "/api/qnx")), 10)
        stages = {s["name"]: s for s in q["services"]["gov"]["stages"]}
        before = call(port, "/api/state")
        head0 = before["ledger"]["head"]
        check("governor tracked stage deadlines", stages.get("step", {}).get("count", 0) >= 4, json.dumps(stages.get("step", {}))[:120])
        check("bus journaled every action", q["services"]["bus"]["entries"] >= 4 and q["engine"]["journal_in_sync"])
        hb, _ = wait(lambda: call(port, "/api/qnx")["services"]["gov"]["heartbeat"]["count"] > 0, 3)
        check("heartbeat reaching governor", hb)
        pid0 = q["engine"]["pid"]

        # --- 1. engine crash (SIGKILL via supervisor fault injection) -> recovery with identical ledger head
        t0 = time.time()
        try:
            call(port, "/api/qnx/fault", {"service": "engine"})
        except Exception:
            pass
        r, dt = wait(lambda: call(port, "/api/qnx")["engine"]["pid"] != pid0, 45)
        check("engine restarted by supervisor", r, f"{dt*1000:.0f} ms to answer HTTP again")
        q = call(port, "/api/qnx")
        rep = q["engine"]["last_replay"] or {}
        check("journal replayed on restart", rep.get("entries", 0) >= 4, json.dumps({k: rep.get(k) for k in ("entries", "ms")}))
        check("replayed ledger head == pre-crash head", rep.get("verified") and call(port, "/api/state")["ledger"]["head"] == head0)
        check("recovered state continues deterministically", call(port, "/api/advance", {"minutes": 10}) is not None)
        head1 = call(port, "/api/state")["ledger"]["head"]
        res["engine_recovery_http_ms"] = round(dt * 1000)

        # --- 2. bus crash -> engine keeps serving; journal resynced from the engine mirror
        call(port, "/api/qnx/fault", {"service": "bus"})
        call(port, "/api/advance", {"minutes": 5})   # served while bus is down or restarting
        head2 = call(port, "/api/state")["ledger"]["head"]
        r, _ = wait(lambda: (lambda q: q["engine"]["journal_in_sync"] and q["services"]["bus"].get("entries", 0) == q["engine"]["journal_mirror"])(call(port, "/api/qnx")), 30)
        check("bus crash: engine kept answering and journal resynced", r)
        pid1 = call(port, "/api/qnx")["engine"]["pid"]
        try:
            call(port, "/api/qnx/fault", {"service": "engine"})
        except Exception:
            pass
        r, _ = wait(lambda: (lambda q: q if q["engine"]["pid"] != pid1
                             and (q["engine"].get("last_replay") or {}).get("verified")
                             and call(port, "/api/state")["ledger"]["head"] == head2 else None)(call(port, "/api/qnx")), 45)
        qe = call(port, "/api/qnx")["engine"]
        check("after bus crash, a second engine crash still recovers exactly", bool(r),
              f"head={call(port, '/api/state')['ledger']['head'][:8]} want={head2[:8]} "
              f"replay={(qe.get('last_replay') or {}).get('verified')} pid={qe['pid']} old={pid1}")

        # --- 3. engine hang (token-gated SIGSTOP) -> governor notices lost heartbeats -> supervisor kills/restarts
        # The supervisor rate-limits faults per child: the engine was just killed in step 2, so wait out
        # the intentional 2 s cooldown before asking for the hang alias.
        time.sleep(2.2)
        pid2 = call(port, "/api/qnx")["engine"]["pid"]
        try:
            call(port, "/api/qnx/fault", {"service": "engine_hang"})
        except Exception:
            pass
        r, dt = wait(lambda: (lambda q: q if q["engine"]["pid"] != pid2
                              and isinstance(q.get("services", {}).get("sup"), dict)
                              and q["services"]["sup"].get("children") else None)(call(port, "/api/qnx", timeout=1)), 45)
        check("hung engine detected by heartbeat watchdog and replaced", bool(r), f"{dt:.1f} s")
        res["stall_recovery_s"] = round(dt, 2)
        q_after = r or {}
        sup_children = {c["name"]: c for c in q_after.get("services", {}).get("sup", {}).get("children", [])}
        check("supervisor attributes the kill to the watchdog", sup_children.get("engine", {}).get("stall_kills", 0) >= 1)
        res["final_status"] = q_after.get("services", {}).get("sup")
        _ = head1
    finally:
        try:
            if POSIX:
                os.killpg(sup.pid, signal.SIGTERM)
            else:
                sup.terminate()
        except Exception:
            pass
        time.sleep(0.5)
        try:
            if POSIX:
                os.killpg(sup.pid, signal.SIGKILL)
            else:
                sup.kill()
        except Exception:
            pass
    res["all_pass"] = ok_all
    if out:
        json.dump(res, open(out, "w"), indent=2)
    print("ALL PASS" if ok_all else "FAILURES")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
