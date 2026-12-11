"""Record the revised live QNX preview with a visible cursor and a real fault.

Usage: python tests/qnx_preview_record.py <base-url> [outdir]
The fault token is read from LIFELINE_FAULT_TOKEN and is never written to the report.
"""
import hashlib, json, os, shutil, subprocess, sys, time
from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000/?session=qnx-demo"
out = sys.argv[2] if len(sys.argv) > 2 else "clips/PREVIEW/v2"
token = os.environ.get("LIFELINE_FAULT_TOKEN", "")
if not token:
    sys.exit("LIFELINE_FAULT_TOKEN is required")
raw = os.path.join(out, "raw")
os.makedirs(raw, exist_ok=True)
checks, errors, t0 = [], [], time.time()
trim_start = 0.0


def check(name, ok, info=""):
    checks.append({"check": name, "result": "PASS" if ok else "FAIL", "info": info})
    print(("PASS " if ok else "FAIL ") + name + (f"  [{info}]" if info else ""))


def elapsed():
    return round(time.time() - t0, 3)


CURSOR_CSS = """
#__lifeline_cursor{position:fixed;left:0;top:0;z-index:2147483647;pointer-events:none;
  transform:translate(-2px,-2px);filter:drop-shadow(0 2px 3px #000c);
  transition:transform .08s ease-out}
#__lifeline_cursor svg{display:block}
#__lifeline_cursor.is-click{transform:translate(-2px,-2px) scale(.92)}
.__lifeline_ring{position:fixed;z-index:2147483646;width:26px;height:26px;margin:-13px 0 0 -13px;
  border:2px solid #43E5CA;border-radius:50%;pointer-events:none;
  box-shadow:0 0 0 3px #43e5ca22,0 0 18px #43e5ca88;
  animation:__lifeline_ring .65s ease-out forwards}
@keyframes __lifeline_ring{0%{opacity:.95;transform:scale(.55)}100%{opacity:0;transform:scale(2.2)}}
"""

CURSOR_JS = """
(() => {
  if (window.__lifelineCursor) return;
  const el = document.createElement("div");
  el.id = "__lifeline_cursor";
  el.innerHTML = '<svg width="26" height="34" viewBox="0 0 26 34" aria-hidden="true">' +
    '<path d="M3 2 22 18 13.5 19.8 18 30 13.5 32 9 21.5 3 27Z" fill="#F3F7FF" ' +
    'stroke="#07131F" stroke-width="1.8" stroke-linejoin="round"/></svg>';
  document.body.appendChild(el);
  const pos = { x: innerWidth / 2, y: innerHeight / 2 };
  window.__lifelineCursor = pos;
  const put = e => { pos.x = e.clientX; pos.y = e.clientY; el.style.left = pos.x + "px"; el.style.top = pos.y + "px"; };
  addEventListener("mousemove", put, { passive: true });
  addEventListener("pointerdown", e => {
    el.classList.add("is-click");
    setTimeout(() => el.classList.remove("is-click"), 120);
    const ring = document.createElement("div");
    ring.className = "__lifeline_ring";
    ring.style.left = e.clientX + "px";
    ring.style.top = e.clientY + "px";
    document.body.appendChild(ring);
    setTimeout(() => ring.remove(), 700);
  }, true);
  put({ clientX: pos.x, clientY: pos.y });
})();
"""


def move_to(pg, x, y, ms=850):
    start = pg.evaluate("() => ({x: window.__lifelineCursor.x, y: window.__lifelineCursor.y})")
    steps = max(10, int(ms / 20))
    for i in range(1, steps + 1):
        t = i / steps
        e = 4 * t * t * t if t < .5 else 1 - pow(-2 * t + 2, 3) / 2
        pg.mouse.move(start["x"] + (x - start["x"]) * e, start["y"] + (y - start["y"]) * e)
        pg.wait_for_timeout(ms / steps)
    pg.mouse.move(x, y)


def click_at(pg):
    pg.mouse.down()
    pg.wait_for_timeout(90)
    pg.mouse.up()


def scroll_to(pg, y, ms=700):
    pg.evaluate(
        """async (target) => {
          const start = scrollY, delta = target - start, t0 = performance.now();
          return new Promise(resolve => {
            const step = now => {
              const t = Math.min(1, (now - t0) / %d);
              const e = t < .5 ? 2*t*t : 1 - Math.pow(-2*t + 2, 2) / 2;
              scrollTo(0, start + delta * e);
              if (t < 1) requestAnimationFrame(step); else resolve();
            };
            requestAnimationFrame(step);
          });
        }""" % ms,
        y,
    )


def center(pg, sel):
    b = pg.locator(sel).bounding_box()
    return (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)


with sync_playwright() as p:
    browser = p.chromium.launch()
    ctx = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        record_video_dir=raw,
        record_video_size={"width": 1920, "height": 1080},
    )
    ctx.add_init_script(
        "try { sessionStorage.setItem('lifeline-fault-token', %s); } catch (e) {}" % json.dumps(token)
    )
    pg = ctx.new_page()
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(base + ("&" if "?" in base else "?") + "nointro", wait_until="domcontentloaded")
    pg.wait_for_selector("#go", timeout=30000)
    pg.wait_for_timeout(500)
    pg.add_style_tag(content=CURSOR_CSS)
    pg.evaluate(CURSOR_JS)
    pg.mouse.move(960, 540)
    pg.wait_for_timeout(250)

    map_btn = center(pg, 'button[data-view="map"]')
    move_to(pg, *map_btn, ms=700)
    pg.wait_for_timeout(450)
    click_at(pg)
    pg.wait_for_selector("#view-map:not([hidden])", timeout=10000)
    pg.wait_for_timeout(650)
    map_ready = elapsed()
    trim_start = max(0.0, map_ready - 0.15)
    check("crisis map opens first", pg.locator("#view-map").is_visible(), f"trim={trim_start:.2f}s")

    move_to(pg, 960, 610, ms=900)
    pg.wait_for_timeout(3600)
    pg.screenshot(path=os.path.join(out, "preview_v2_map.png"), full_page=False)
    check("visible synthetic cursor over the crisis map",
          pg.evaluate("() => !!document.querySelector('#__lifeline_cursor') && window.__lifelineCursor.x > 0"))

    res_btn = center(pg, 'button[data-view="resilience"]')
    move_to(pg, *res_btn, ms=750)
    pg.wait_for_timeout(550)
    click_at(pg)
    pg.wait_for_selector("#view-resilience:not([hidden])", timeout=10000)
    pg.wait_for_function(
        "() => /QNX real-time layer connected/.test(document.querySelector('#rc-banner')?.textContent || '')",
        timeout=30000,
    )
    pg.wait_for_timeout(1200)
    pg.screenshot(path=os.path.join(out, "preview_v2_resilience.png"), full_page=False)
    check("Resilience Center connected to the live QNX target",
          "QNX real-time layer connected" in pg.inner_text("#rc-banner"))
    check("architecture, proof and timeline are visible",
          pg.locator("#rc-arch").is_visible() and pg.locator("#rc-proof").is_visible() and pg.locator("#rc-timeline").is_visible())

    pg.locator("#rc-fault-grid").scroll_into_view_if_needed()
    pg.wait_for_timeout(900)
    btn = pg.locator('[data-fault="engine_hang"]')
    btn.wait_for(state="visible", timeout=10000)
    pg.wait_for_function("() => !document.querySelector('[data-fault=\"engine_hang\"]')?.disabled", timeout=10000)
    check("fault control armed", not btn.is_disabled())
    bx = center(pg, '[data-fault="engine_hang"]')
    move_to(pg, *bx, ms=750)
    pg.wait_for_timeout(750)
    click_at(pg)
    pg.wait_for_timeout(150)
    check("click indicator rendered", pg.locator(".__lifeline_ring").count() >= 1)
    pg.wait_for_timeout(1250)
    pg.screenshot(path=os.path.join(out, "preview_v2_fault_sent.png"), full_page=False)
    fault_log = pg.inner_text("#rc-fault-log")
    check("genuine hang-engine fault accepted", ("Fault sent to engine_hang" in fault_log or "accepted" in fault_log.lower()), fault_log[:160])

    scroll_to(pg, 0, ms=750)
    move_to(pg, 1640, 610, ms=450)
    rest = pg.evaluate("() => ({x: window.__lifelineCursor.x, y: window.__lifelineCursor.y})")
    pg.wait_for_function(
        """() => {
          const g = document.querySelector('#rc-arch [data-node="engine"]');
          const badge = document.querySelector('#rc-proof-badge');
          return !!g && g.classList.contains('is-fault-verified') &&
            /verified/i.test(badge?.textContent || '');
        }""",
        timeout=30000,
    )
    pg.wait_for_timeout(900)
    rest2 = pg.evaluate("() => ({x: window.__lifelineCursor.x, y: window.__lifelineCursor.y})")
    check("cursor remains stationary through recovery", rest == rest2)
    pg.wait_for_timeout(1200)
    pg.screenshot(path=os.path.join(out, "preview_v2_verified.png"), full_page=False)

    timeline = pg.inner_text("#rc-timeline").lower()
    proof = pg.inner_text("#rc-proof")
    replay = pg.inner_text("#rc-recovery").lower()
    check("watchdog/restart events are present",
          "watchdog" in timeline or "fault detected" in timeline or "restart" in timeline)
    check("recovery completed event is present", "recovery completed" in timeline)
    check("recovery proof has measured timings", "complete recovery" in proof.lower() and "-" not in proof.split("Complete recovery", 1)[-1].split("fault sent", 1)[0])
    check("ledger replay verified", "hash chain verified" in replay)

    pg.evaluate("window.scrollTo(0, 0)")
    map_btn = center(pg, 'button[data-view="map"]')
    move_to(pg, *map_btn, ms=750)
    pg.wait_for_timeout(500)
    click_at(pg)
    pg.wait_for_selector("#view-map:not([hidden])", timeout=10000)
    pg.wait_for_timeout(1200)
    pg.screenshot(path=os.path.join(out, "preview_v2_return_map.png"), full_page=False)
    check("preview returns to the continuing crisis mission", pg.locator("#view-map").is_visible())

    expected = ("ERR_EMPTY_RESPONSE", "ERR_INVALID_HTTP_RESPONSE", "ERR_CONNECTION_REFUSED", "ERR_CONNECTION_RESET", "Failed to fetch")
    unexpected = [e for e in errors if not any(k in e for k in expected)]
    check("no unexpected console or page errors", not unexpected, "; ".join(unexpected[:3]))
    video = str(pg.video.path())
    ctx.close()
    browser.close()

raw_duration = float(subprocess.check_output([
    "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", video
]).decode().strip())
final = os.path.join(out, "LIFELINE_RT_QNX_recovery_preview_v2.mp4")
subprocess.check_call([
    "ffmpeg", "-y", "-v", "error", "-ss", f"{trim_start:.3f}", "-i", video,
    "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
    "-movflags", "+faststart", "-an", "-map_metadata", "-1", final
])
probe = json.loads(subprocess.check_output([
    "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
    "-of", "json", final
]).decode())
streams = probe.get("streams", [])
v = next((s for s in streams if s.get("codec_type") == "video"), {})
a = [s for s in streams if s.get("codec_type") == "audio"]
duration = float(probe.get("format", {}).get("duration", 0))
fps = v.get("r_frame_rate", "")
check("final video is 1920x1080", v.get("width") == 1920 and v.get("height") == 1080, f"{v.get('width')}x{v.get('height')}")
check("final video is 30 fps", fps == "30/1", fps)
check("final video is silent", not a)
check("final video is 20-30 seconds", 20 <= duration <= 30, f"{duration:.2f}s")
check("final video starts at the crisis map", trim_start > 0, f"trim={trim_start:.2f}s raw={raw_duration:.2f}s")
sha = hashlib.sha256(open(final, "rb").read()).hexdigest().upper()
check("final video has a SHA256", bool(sha), sha)

report = {
    "checks": checks,
    "errors": errors,
    "expected_transient_errors": len(errors) - len(unexpected),
    "raw_video": video,
    "raw_duration": raw_duration,
    "trim_start": trim_start,
    "video": final,
    "duration": duration,
    "width": v.get("width"),
    "height": v.get("height"),
    "fps": fps,
    "audio_streams": len(a),
    "sha256": sha,
}
with open(os.path.join(out, "preview_v2_results.json"), "w") as f:
    json.dump(report, f, indent=1)
print(json.dumps({k: report[k] for k in ("video", "duration", "width", "height", "fps", "audio_streams", "sha256")}, indent=1))
sys.exit(0 if all(c["result"] == "PASS" for c in checks) else 1)
