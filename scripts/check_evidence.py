#!/usr/bin/env python3
"""Evaluates evidence collected by scripts/verify_qnx.sh. Never reports QNX success unless the evidence says
the code really ran on QNX. Usage: check_evidence.py <evidence/qnx dir>   (runs on the target or on the host)"""
import json, os, sys

d = sys.argv[1] if len(sys.argv) > 1 else "evidence/qnx"
rows, hard_fail = [], False


def load(name):
    try:
        return json.load(open(os.path.join(d, name)))
    except Exception:
        return None


def text(name):
    try:
        return open(os.path.join(d, name), errors="replace").read()
    except Exception:
        return ""


def add(status, name, detail=""):
    global hard_fail
    rows.append((status, name, detail))
    if status == "FAIL":
        hard_fail = True


ev, rec, e2e = load("qnx_evidence.json"), load("qnx_recovery.json"), load("e2e_recovery.json")
sysinfo = text("system.txt")
add("PASS" if "uname:" in sysinfo and "QNX" in sysinfo else "FAIL", "target system identity captured",
    sysinfo.splitlines()[0][:120] if sysinfo else "system.txt missing")
genuine = bool(ev and ev.get("genuine_qnx") and ev.get("platform") == "QNX"
               and ev.get("uname", {}).get("sysname") == "QNX" and "QNX" in sysinfo)
add("PASS" if genuine else "FAIL", "ran on genuine QNX (uname + __QNXNTO__ + non-mock build)",
    (ev or {}).get("uname", {}).get("release", "no evidence file") if ev else "qnx_evidence.json missing")
if ev:
    add("PASS" if ev.get("rt_priorities_granted") else "WARN", "SCHED_FIFO priorities granted",
        "if WARN: run as root or grant PROCMGR_AID_SCHEDULE; timing numbers are not meaningful otherwise")
    j = {c["case"]: c for c in ev.get("timer_pulse_jitter", [])}
    if "loaded_rt_priority_50_vs_hogs_20" in j and "loaded_low_priority_10_vs_hogs_20" in j:
        hi, lo = j["loaded_rt_priority_50_vs_hogs_20"], j["loaded_low_priority_10_vs_hogs_20"]
        add("PASS" if hi["ticks"] >= 0.9 * 1000 else "WARN", "RT thread keeps its 1 kHz timer under CPU saturation",
            f"ticks={hi['ticks']} p99={hi['jitter_us']['p99']} us max={hi['jitter_us']['max']} us")
        add("INFO", "same timer at priority below the hogs", f"ticks={lo['ticks']} p99={lo['jitter_us']['p99']} us")
    else:
        add("FAIL", "RT timer saturation cases present", "timer_pulse_jitter cases missing")
    pi = {c["case"]: c for c in ev.get("priority_inheritance", [])}
    a, b = pi.get("inherit_default_channel"), pi.get("fixed_priority_channel")
    if a:
        add("PASS" if a["timeouts_100ms"] == 0 and a["completed"] == a["messages"] else "FAIL",
            "priority inheritance: priority-45 client is served promptly by a priority-10 server under CPU saturation",
            f"p50={a['round_trip_us']['p50']} us p99={a['round_trip_us']['p99']} us timeouts={a['timeouts_100ms']}")
    else:
        add("FAIL", "priority-inheritance case present", "inherit_default_channel missing")
    if a and b:
        add("INFO", "same exchange with _NTO_CHF_FIXED_PRIORITY (no inheritance = priority inversion)",
            f"completed={b['completed']}/{b['messages']} timeouts={b['timeouts_100ms']}")
    bi = ev.get("bounded_ipc", {})
    add("PASS" if bi.get("errno_is_ETIMEDOUT") and 45 <= bi.get("measured_ms", 0) <= 90 else "FAIL",
        "TimerTimeout bounds a MsgSend to a non-replying server", f"requested 50 ms, measured {bi.get('measured_ms')} ms")
else:
    add("FAIL", "selftest evidence present", "qnx_evidence.json missing")
if rec and rec.get("recovery"):
    add("PASS" if rec.get("genuine_qnx") else "FAIL", "recovery timing ran on QNX", str(rec.get("platform")))
    for r in rec["recovery"]:
        add("PASS" if r["recovered"] == r["kills"] else "FAIL", f"supervisor recovers killed {r['service']}",
            f"{r['recovered']}/{r['kills']} avg={r['avg_ms']} ms max={r['max_ms']} ms")
else:
    add("FAIL", "service kill/recovery timing", "qnx_recovery.json missing or has no recovery data")
if e2e:
    checks = e2e.get("checks", [])
    add("PASS" if e2e.get("all_pass") and e2e.get("genuine_qnx") and e2e.get("platform") == "QNX" and checks
        else "FAIL", "engine crash -> journal replay -> identical ledger head (full stack on QNX)",
        f"{sum(bool(c.get('pass')) for c in checks)}/{len(checks)} checks; engine back in "
        f"{e2e.get('engine_recovery_http_ms')} ms; watchdog {e2e.get('stall_recovery_s')} s")
    if checks and not all(c.get("pass") for c in checks):
        add("FAIL", "every end-to-end check passed",
            ", ".join(c.get("name", "?") for c in checks if not c.get("pass"))[:300])
    names = {c.get("name") for c in checks}
    for need in ("stack starts (supervisor -> bus, governor, engine)",
                 "replayed ledger head == pre-crash head",
                 "hung engine detected by heartbeat watchdog and replaced"):
        add("PASS" if need in names else "FAIL", "e2e includes: " + need)
else:
    add("FAIL", "end-to-end engine recovery", "needs python3 on the target and e2e_recovery.json; see docs/QNX_SETUP.md")
add("PASS" if "status" in text("dev_lifeline.txt") else "FAIL", "/dev/lifeline resource manager present",
    text("dev_lifeline.txt").strip().replace("\n", " | ")[:120])
add("PASS" if text("rm_ingest.txt").strip() == "ok" else "FAIL",
    "echo text > /dev/lifeline/ingest reached the engine")
try:
    st = json.loads(text("dev_lifeline_status.json"))
    kids = (st.get("sup") or {}).get("children") or st.get("children") or []
    add("PASS" if kids and all(c.get("state") == "up" for c in kids) else "FAIL",
        "/dev/lifeline/status reports every supervised service up",
        ", ".join(f"{c.get('name')}={c.get('state')}" for c in kids)[:160] or "no children")
except Exception as ex:
    add("FAIL", "/dev/lifeline/status is valid JSON", str(ex)[:120])
for s, n, dt in rows:
    print(f"{s:8} {n}" + (f"  [{dt}]" if dt else ""))
verdict = "QNX VERIFIED" if genuine and not hard_fail else "NOT VERIFIED"
print("\nVERDICT:", verdict, "(WARN/NOT RUN items are listed above; fix or disclose them)")
sys.exit(0 if verdict == "QNX VERIFIED" else 1)
