"""Record the 28-clip LIFELINE RT production from the live QNX application.

Usage: python app/tests/final_clip_record.py <base-url> [outdir]
Requires LIFELINE_FAULT_TOKEN in the environment. The token is never written to
the report or the video. The master recording is cut into review clips with
ffmpeg; every clip is checked for 1920x1080, 30 fps, and no audio.
"""
import hashlib, json, os, subprocess, sys, time
from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"
OUT = sys.argv[2] if len(sys.argv) > 2 else "clips/raw"
TOKEN = os.environ.get("LIFELINE_FAULT_TOKEN", "").strip()
if not TOKEN:
    sys.exit("LIFELINE_FAULT_TOKEN is required")
SID = "final" + time.strftime("%Y%m%d%H%M%S")
os.makedirs(OUT, exist_ok=True)
RAW = os.path.join(OUT, "raw_master")
os.makedirs(RAW, exist_ok=True)

CLIPS = [
    ("01", "SCENE_04_CLIP_01_Product_Reveal.mp4", "Product Reveal and Cinematic City Overview"),
    ("02", "SCENE_05_CLIP_02_Living_City.mp4", "Living City and Moving Response Teams"),
    ("03", "SCENE_05_CLIP_03_Crisis_Escalation.mp4", "Crisis Escalation"),
    ("04", "SCENE_06_CLIP_04_Incoming_Intelligence.mp4", "Incoming Intelligence Reports"),
    ("05", "SCENE_06_CLIP_05_Genuine_Gemini_Extraction.mp4", "Genuine Gemini Report Extraction"),
    ("06", "SCENE_07_CLIP_06_Evidence_Verification.mp4", "Evidence Verification"),
    ("07", "SCENE_07_CLIP_07_Invalid_Decision_Detection.mp4", "Invalid Decision Detection"),
    ("08", "SCENE_08_CLIP_08_Decision_Network.mp4", "Interactive Decision Network"),
    ("09", "SCENE_08_CLIP_09_Intelligent_Focus.mp4", "Intelligent Focus and Dependency Propagation"),
    ("10", "SCENE_09_CLIP_10_Adaptive_Replanning.mp4", "Adaptive Response Planning"),
    ("11", "SCENE_09_CLIP_11_Plan_Comparison.mp4", "Before and After Plan Comparison"),
    ("12", "SCENE_09_CLIP_12_Multi_Agent_Intelligence.mp4", "Multi-Agent Intelligence"),
    ("13", "SCENE_09_CLIP_13_Critic_Approval.mp4", "Independent Critic and Human Approval"),
    ("14", "SCENE_10_CLIP_14_Audit_History.mp4", "Audit History and Verified Decisions"),
    ("15", "SCENE_11_CLIP_15_Resilience_Overview.mp4", "Resilience Center Overview"),
    ("16", "SCENE_11_CLIP_16_Live_QNX_Health.mp4", "Live QNX System Health"),
    ("17", "SCENE_11_CLIP_17_Interactive_Architecture.mp4", "Interactive System Architecture"),
    ("18", "SCENE_11_CLIP_18_Genuine_QNX_Runtime.mp4", "Genuine QNX Runtime"),
    ("19", "SCENE_12_CLIP_19_Engine_Failure_Detection.mp4", "Engine Failure Detection"),
    ("20", "SCENE_13_CLIP_20_Automatic_Recovery.mp4", "Automatic Process Recovery"),
    ("21", "SCENE_14_CLIP_21_Journal_Replay.mp4", "Journal Replay"),
    ("22", "SCENE_14_CLIP_22_Verified_Reconstruction.mp4", "Verified State Reconstruction"),
    ("23", "SCENE_13_CLIP_23_Watchdog_Hang_Recovery.mp4", "Watchdog Hang Recovery"),
    ("24", "SCENE_14_CLIP_24_Recovery_Timeline.mp4", "Live Recovery Timeline"),
    ("25", "SCENE_15_CLIP_25_Performance_Metrics.mp4", "Real Performance Metrics"),
    ("26", "SCENE_16_CLIP_26_Fault_To_Recovery_Journey.mp4", "Complete Fault-to-Recovery Journey"),
    ("27", "SCENE_15_CLIP_27_QNX_Resource_Manager.mp4", "QNX Native Resource Manager"),
]
BY_ID = {c[0]: c for c in CLIPS}
CHECKS, ERRORS, MARKS = [], [], {}
T0 = None


def check(name, ok, info=""):
    CHECKS.append({"check": name, "result": "PASS" if ok else "FAIL", "info": info})
    print(("PASS " if ok else "FAIL ") + name + (f"  [{info}]" if info else ""))


def elapsed():
    return round(time.time() - T0, 3)


def wait(ms):
    pg.wait_for_timeout(ms)


def begin(cid):
    wait(450)
    MARKS[cid] = {"start": elapsed()}


def end(cid):
    wait(750)
    MARKS[cid]["end"] = elapsed()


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


def move_to(x, y, ms=800):
    start = pg.evaluate("() => ({x: window.__lifelineCursor.x, y: window.__lifelineCursor.y})")
    steps = max(10, int(ms / 20))
    for i in range(1, steps + 1):
        t = i / steps
        e = 4 * t * t * t if t < .5 else 1 - pow(-2 * t + 2, 3) / 2
        pg.mouse.move(start["x"] + (x - start["x"]) * e, start["y"] + (y - start["y"]) * e)
        wait(ms / steps)
    pg.mouse.move(x, y)


def click_at():
    pg.mouse.down()
    wait(90)
    pg.mouse.up()


def center(sel):
    loc = pg.locator(sel).first
    loc.wait_for(state="visible", timeout=20000)
    loc.scroll_into_view_if_needed()
    wait(260)
    b = loc.bounding_box()
    return (b["x"] + b["width"] / 2, b["y"] + b["height"] / 2)


def click_sel(sel, pause=650, ms=700):
    x, y = center(sel)
    move_to(x, y, ms)
    wait(180)
    click_at()
    wait(pause)


def click_locator(loc, pause=650, ms=700):
    loc.wait_for(state="visible", timeout=20000)
    loc.scroll_into_view_if_needed()
    wait(260)
    b = loc.bounding_box()
    move_to(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms)
    wait(180)
    click_at()
    wait(pause)


def hover_sel(sel, ms=800, pause=400):
    x, y = center(sel)
    move_to(x, y, ms)
    wait(pause)


def scroll_y(y, ms=650):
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


def go_view(name, pause=850):
    click_sel(f'#mainnav button[data-view="{name}"]', pause=pause, ms=650)
    pg.wait_for_selector(f"#view-{name}:not([hidden])", timeout=15000)
    scroll_y(0, ms=420)
    wait(pause)


def state():
    return pg.evaluate("() => window.LIFELINE_TEST.state()")


def wait_phase(n, timeout=180000):
    pg.wait_for_function(
        "n => window.LIFELINE_TEST.state().meta.phases.filter(p => p.done).length >= n",
        arg=n, timeout=timeout,
    )
    wait(900)


def run_step(n):
    scroll_y(0, ms=350)
    click_sel("#go", pause=250, ms=450)
    wait_phase(n)


def approve_current(wait_approved=True):
    go_view("plans")
    scroll_y(0, ms=300)
    click_sel("#approve", pause=500, ms=500)
    if pg.locator("#ack").count():
        if not pg.locator("#ack").is_checked():
            click_sel("#ack", pause=250, ms=350)
    pg.wait_for_function("() => !document.querySelector('#ap')?.disabled", timeout=15000)
    click_sel("#ap", pause=900, ms=550)
    if wait_approved:
        pg.wait_for_function("() => window.LIFELINE_TEST.state().approval.state === 'approved'", timeout=30000)
        wait(1200)


with sync_playwright() as p:
    browser = p.chromium.launch()
    T0 = time.time()
    ctx = browser.new_context(
        viewport={"width": 1920, "height": 1080},
        record_video_dir=RAW,
        record_video_size={"width": 1920, "height": 1080},
    )
    ctx.add_init_script(
        "try { sessionStorage.setItem('lifeline-fault-token', %s); } catch (e) {}" % json.dumps(TOKEN)
    )
    pg = ctx.new_page()
    pg.on("console", lambda m: ERRORS.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: ERRORS.append(str(e)))
    pg.goto(f"{BASE.rstrip('/')}/?session={SID}", wait_until="domcontentloaded")
    pg.wait_for_selector("#intro:not([hidden]), #mainnav", timeout=30000)
    pg.wait_for_selector("#intro:not([hidden])", timeout=30000)
    pg.add_style_tag(content=CURSOR_CSS)
    pg.evaluate(CURSOR_JS)
    pg.mouse.move(960, 540)
    wait(500)

    begin("01")
    wait(900)
    move_to(1500, 610, ms=1300)
    wait(900)
    click_sel("#introskip", pause=900, ms=900)
    pg.wait_for_selector("#view-overview:not([hidden])", timeout=15000)
    wait(1000)
    move_to(760, 720, ms=1000)
    wait(700)
    click_sel("#ov-map", pause=1000, ms=800)
    pg.wait_for_selector("#view-map:not([hidden])", timeout=10000)
    wait(900)
    move_to(940, 600, ms=900)
    wait(500)
    click_sel("#zin", pause=500, ms=450)
    click_sel("#zin", pause=700, ms=350)
    move_to(1050, 650, ms=800)
    wait(600)
    end("01")

    run_step(1)
    approve_current()

    pg.wait_for_selector("#view-map:not([hidden])", timeout=15000)
    wait(900)
    begin("02")
    if not pg.evaluate("() => window.LIFELINE_TEST.ui().playing"):
        click_sel("#tlplay", pause=500, ms=600)
    wait(1900)
    move_to(690, 565, ms=1200)
    wait(700)
    click_sel("#zin", pause=900, ms=450)
    move_to(940, 690, ms=900)
    wait(900)
    end("02")

    begin("03")
    scroll_y(0, ms=350)
    click_sel("#go", pause=300, ms=450)
    wait_phase(2)
    pg.wait_for_selector(".impact.bad", timeout=20000)
    wait(900)
    hover_sel(".impact.bad", ms=700, pause=1200)
    scroll_y(0, ms=400)
    wait(500)
    end("03")

    go_view("intel", pause=700)
    begin("04")
    wait(800)
    click_sel("#feed article.rep", pause=900, ms=700)
    wait(900)
    hover_sel("#feed article.rep", ms=600, pause=700)
    end("04")

    go_view("agents", pause=700)
    begin("05")
    wait(900)
    scroll_y(260, ms=650)
    wait(900)
    hover_sel("#agents-status", ms=650, pause=900)
    go_view("intel", pause=650)
    gem = pg.locator('#feed article.rep:has-text("Extractor: gemini")').first
    if gem.count() == 0:
        gem = pg.locator("#feed article.rep").first
    click_locator(gem, pause=900, ms=700)
    hover_sel("#ctx", ms=600, pause=1100)
    end("05")

    go_view("intel", pause=650)
    begin("06")
    click_sel('#intel-filters [data-filter="issues"]', pause=700, ms=550)
    wait(500)
    scroll_y(500, ms=650)
    wait(500)
    ev = pg.locator("#intel-verify [data-ev], #feed [data-ev]").first
    if ev.count():
        ev.scroll_into_view_if_needed()
        wait(300)
        b = ev.bounding_box()
        move_to(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms=700)
        wait(200)
        click_at()
        wait(900)
        hover_sel("#ctx", ms=550, pause=900)
    end("06")

    run_step(3)
    go_view("plans", pause=650)
    begin("07")
    wait(600)
    bad = pg.locator("article.mis.bad, article.mis .chip.bad, .impact.bad").first
    if bad.count():
        bad.scroll_into_view_if_needed()
        wait(300)
        b = bad.bounding_box()
        move_to(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms=700)
        wait(250)
        click_at()
        wait(900)
    scroll_y(420, ms=600)
    wait(600)
    end("07")

    go_view("network", pause=750)
    begin("08")
    wait(800)
    click_sel("#netexpand", pause=1000, ms=700)
    pg.wait_for_selector("#netmodal:not([hidden])", timeout=10000)
    wait(800)
    move_to(960, 575, ms=900)
    wait(500)
    pg.mouse.wheel(0, -320)
    wait(800)
    end("08")
    click_sel("#netclose", pause=500, ms=400)

    go_view("network", pause=650)
    begin("09")
    node = pg.locator('#network-body .nn[data-ent^="dec:"]').first
    if node.count():
        node.scroll_into_view_if_needed()
        wait(300)
        b = node.bounding_box()
        move_to(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms=750)
        wait(250)
        click_at()
        wait(1100)
        hover_sel("#ctx", ms=550, pause=900)
    end("09")

    go_view("plans", pause=650)
    begin("10")
    wait(700)
    imp = pg.locator(".impact.bad").first
    if imp.count():
        imp.scroll_into_view_if_needed()
        wait(350)
        hover_sel(".impact.bad", ms=700, pause=1300)
    wait(500)
    click_sel("#plans-map", pause=1000, ms=650)
    pg.wait_for_selector("#view-map:not([hidden])", timeout=10000)
    wait(900)
    move_to(870, 600, ms=900)
    wait(900)
    end("10")

    begin("11")
    scroll_y(0, ms=350)
    click_sel("#go", pause=300, ms=450)
    wait_phase(4)
    go_view("plans", pause=650)
    click_sel('#tabs [data-tab="compare"]', pause=750, ms=550)
    wait(700)
    scroll_y(240, ms=650)
    wait(900)
    end("11")

    go_view("agents", pause=700)
    begin("12")
    wait(800)
    scroll_y(220, ms=650)
    wait(700)
    rail = pg.locator("#agents-rail [data-agent]").first
    if rail.count():
        rail.scroll_into_view_if_needed()
        wait(300)
        b = rail.bounding_box()
        move_to(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms=700)
        wait(200)
        click_at()
        wait(900)
    scroll_y(620, ms=650)
    wait(900)
    end("12")

    run_step(5)
    go_view("plans", pause=650)
    begin("13")
    wait(700)
    scroll_y(0, ms=300)
    click_sel("#approve", pause=600, ms=600)
    details = pg.locator("#approve details").first
    if details.count():
        click_locator(details, pause=700, ms=550)
    if pg.locator("#ack").count():
        if not pg.locator("#ack").is_checked():
            click_sel("#ack", pause=300, ms=400)
    pg.wait_for_function("() => !document.querySelector('#ap')?.disabled", timeout=15000)
    wait(400)
    click_sel("#ap", pause=1200, ms=550)
    pg.wait_for_function("() => window.LIFELINE_TEST.state().approval.state === 'approved'", timeout=30000)
    wait(1200)
    end("13")

    go_view("audit", pause=800)
    begin("14")
    wait(800)
    if pg.locator("#verifyledger").count():
        click_sel("#verifyledger", pause=900, ms=650)
    wait(500)
    scroll_y(430, ms=650)
    wait(700)
    click_sel('#timeline [data-mode="hist"]', pause=700, ms=550)
    wait(700)
    sl = pg.locator("#tl")
    if sl.count():
        sl.scroll_into_view_if_needed()
        wait(300)
        b = sl.bounding_box()
        move_to(b["x"] + b["width"] * 0.62, b["y"] + b["height"] / 2, ms=700)
        wait(200)
        click_at()
        wait(1100)
    end("14")

    go_view("resilience", pause=900)
    pg.wait_for_function(
        "() => /QNX real-time layer connected/.test(document.querySelector('#rc-banner')?.textContent || '')",
        timeout=30000,
    )
    wait(1200)
    begin("15")
    wait(900)
    hover_sel("#rc-arch", ms=800, pause=1200)
    scroll_y(230, ms=650)
    wait(800)
    end("15")

    begin("16")
    scroll_y(980, ms=700)
    wait(800)
    hover_sel("#rc-cards", ms=700, pause=1300)
    end("16")

    scroll_y(0, ms=500)
    begin("17")
    arch_bus = center('#rc-arch [data-node="bus"]')
    move_to(*arch_bus, ms=700)
    wait(250)
    click_at()
    wait(2300)
    arch_gov = center('#rc-arch [data-node="governor"]')
    move_to(*arch_gov, ms=650)
    wait(250)
    click_at()
    wait(2300)
    end("17")

    begin("18")
    scroll_y(0, ms=400)
    arch_eng = center('#rc-arch [data-node="engine"]')
    move_to(*arch_eng, ms=700)
    wait(250)
    click_at()
    wait(2300)
    hover_sel("#rc-arch-state", ms=600, pause=900)
    scroll_y(950, ms=600)
    wait(900)
    end("18")

    begin("19")
    scroll_y(1450, ms=700)
    wait(800)
    btn = pg.locator('[data-fault="engine_hang"]')
    btn.wait_for(state="visible", timeout=15000)
    pg.wait_for_function("() => !document.querySelector('[data-fault=\"engine_hang\"]')?.disabled", timeout=15000)
    b = btn.bounding_box()
    move_to(b["x"] + b["width"] / 2, b["y"] + b["height"] / 2, ms=750)
    wait(300)
    click_at()
    wait(1800)
    scroll_y(0, ms=600)
    wait(700)
    hover_sel("#rc-arch-state", ms=600, pause=900)
    end("19")

    begin("23")
    scroll_y(1150, ms=600)
    wait(800)
    pg.wait_for_function(
        """() => /watchdog|fault detected|fault accepted|recovery completed/i.test(
            document.querySelector('#rc-timeline')?.textContent || '') ||
            /verified/i.test(document.querySelector('#rc-proof-badge')?.textContent || '')""",
        timeout=90000,
    )
    wait(1600)
    hover_sel("#rc-timeline", ms=650, pause=1400)
    end("23")

    pg.wait_for_function(
        "() => /verified/i.test(document.querySelector('#rc-proof-badge')?.textContent || '')",
        timeout=45000,
    )
    wait(1200)
    scroll_y(0, ms=600)
    begin("20")
    wait(800)
    hover_sel("#rc-proof", ms=700, pause=1300)
    hover_sel('#rc-arch [data-node="engine"]', ms=600, pause=1100)
    end("20")

    begin("21")
    scroll_y(500, ms=650)
    wait(800)
    hover_sel("#rc-recovery", ms=700, pause=1500)
    end("21")

    scroll_y(0, ms=500)
    begin("22")
    wait(800)
    hover_sel("#rc-proof", ms=700, pause=1500)
    end("22")

    begin("24")
    scroll_y(1120, ms=650)
    wait(700)
    hover_sel("#rc-timeline", ms=700, pause=1600)
    scroll_y(1320, ms=550)
    wait(700)
    end("24")

    scroll_y(0, ms=500)
    begin("26")
    wait(700)
    hover_sel("#rc-proof", ms=650, pause=900)
    wait(400)
    click_sel('#mainnav button[data-view="map"]', pause=1100, ms=650)
    pg.wait_for_selector("#view-map:not([hidden])", timeout=10000)
    wait(1100)
    move_to(900, 610, ms=900)
    wait(900)
    end("26")

    go_view("resilience", pause=800)
    begin("25")
    scroll_y(1750, ms=700)
    wait(800)
    hover_sel("#rc-metrics", ms=700, pause=1200)
    scroll_y(2100, ms=600)
    wait(700)
    hover_sel("#rc-perf", ms=650, pause=1200)
    end("25")

    scroll_y(0, ms=500)
    begin("27")
    wait(700)
    arch_rm = center('#rc-arch [data-node="rm"]')
    move_to(*arch_rm, ms=700)
    wait(300)
    click_at()
    wait(2300)
    hover_sel("#rc-arch-state", ms=600, pause=800)
    scroll_y(980, ms=600)
    wait(700)
    hover_sel("#rc-cards", ms=650, pause=1200)
    end("27")

    expected = ("ERR_EMPTY_RESPONSE", "ERR_INVALID_HTTP_RESPONSE", "ERR_CONNECTION_REFUSED",
                "ERR_CONNECTION_RESET", "Failed to fetch")
    unexpected = [e for e in ERRORS if not any(k in e for k in expected)]
    final_state = state()
    video = str(pg.video.path())
    ctx.close()
    browser.close()

master = video
raw_duration = float(subprocess.check_output([
    "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", master
]).decode().strip())
report = {
    "session": SID,
    "master": master,
    "master_duration": raw_duration,
    "clips": [],
    "marks": MARKS,
    "errors": ERRORS,
    "unexpected_errors": unexpected,
    "gemini": (final_state.get("meta", {}).get("extractor") if final_state else {}),
    "qnx_proof": pg.inner_text("#rc-proof") if False else "",
}
for cid, name, title in CLIPS:
    if cid not in MARKS or "end" not in MARKS[cid]:
        report["clips"].append({"clip": cid, "file": name, "result": "FAIL", "error": "missing marks"})
        check(f"clip {cid} recorded", False, "missing marks")
        continue
    start = max(0.0, MARKS[cid]["start"] - 0.45)
    end = min(raw_duration, MARKS[cid]["end"] + 0.45)
    dst = os.path.join(OUT, name)
    if end - start < 3.0:
        report["clips"].append({"clip": cid, "file": dst, "result": "FAIL", "start": start, "end": end, "error": "too short"})
        check(f"clip {cid} duration", False, f"{end-start:.2f}s")
        continue
    subprocess.check_call([
        "ffmpeg", "-y", "-v", "error", "-ss", f"{start:.3f}", "-to", f"{end:.3f}", "-i", master,
        "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "18",
        "-movflags", "+faststart", "-an", "-map_metadata", "-1", dst,
    ])
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
        "-of", "json", dst
    ]).decode())
    streams = probe.get("streams", [])
    v = next((s for s in streams if s.get("codec_type") == "video"), {})
    a = [s for s in streams if s.get("codec_type") == "audio"]
    duration = float(probe.get("format", {}).get("duration", 0))
    ok = v.get("width") == 1920 and v.get("height") == 1080 and v.get("r_frame_rate") == "30/1" and not a
    check(f"clip {cid} {title}", ok, f"{duration:.2f}s {v.get('width')}x{v.get('height')} {v.get('r_frame_rate')} audio={len(a)}")
    report["clips"].append({
        "clip": cid, "title": title, "file": dst, "result": "PASS" if ok else "FAIL",
        "start": round(start, 3), "end": round(end, 3), "duration": duration,
        "width": v.get("width"), "height": v.get("height"), "fps": v.get("r_frame_rate"),
        "audio_streams": len(a), "sha256": hashlib.sha256(open(dst, "rb").read()).hexdigest().upper(),
    })

codelab = os.path.join(OUT, "SCENE_15_CLIP_28_Verified_Codelab.mp4")
if os.path.exists(codelab):
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_type,width,height,r_frame_rate:format=duration",
        "-of", "json", codelab
    ]).decode())
    v = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})
    a = [s for s in probe.get("streams", []) if s.get("codec_type") == "audio"]
    duration = float(probe.get("format", {}).get("duration", 0))
    ok = v.get("width") == 1920 and v.get("height") == 1080 and v.get("r_frame_rate") == "30/1" and not a
    check("clip 28 Verified Codelab Execution", ok, f"{duration:.2f}s {v.get('width')}x{v.get('height')} {v.get('r_frame_rate')} audio={len(a)}")
    report["clips"].append({"clip": "28", "title": "Verified Codelab Execution", "file": codelab,
                            "result": "PASS" if ok else "FAIL", "duration": duration,
                            "width": v.get("width"), "height": v.get("height"), "fps": v.get("r_frame_rate"),
                            "audio_streams": len(a), "sha256": hashlib.sha256(open(codelab, "rb").read()).hexdigest().upper()})
else:
    check("clip 28 Verified Codelab Execution", False, "missing")
    report["clips"].append({"clip": "28", "result": "FAIL", "error": "missing"})

gem = report.get("gemini") or {}
check("live Gemini configured", gem.get("mode") == "gemini" and gem.get("live") is True, json.dumps({k: gem.get(k) for k in ("mode", "live", "status")}))
stats = gem.get("stats") or {}
check("live Gemini calls succeeded", stats.get("calls", 0) > 0 and stats.get("ok", 0) > 0 and stats.get("fallback", 0) == 0,
      f"calls={stats.get('calls')} ok={stats.get('ok')} fallback={stats.get('fallback')} failed={stats.get('failed')}")
check("no unexpected page errors", not unexpected, "; ".join(unexpected[:3]))
check("all 28 clips present", len([c for c in report["clips"] if c.get("result") == "PASS"]) == 28,
      f"{len([c for c in report['clips'] if c.get('result') == 'PASS'])}/28")

report["checks"] = CHECKS
report["result"] = "PASS" if all(c["result"] == "PASS" for c in CHECKS) else "FAIL"
with open(os.path.join(OUT, "final_clip_record.json"), "w", encoding="utf-8") as f:
    json.dump(report, f, indent=1)
print(json.dumps({"result": report["result"], "clips": len(report["clips"]), "master": master,
                  "master_duration": raw_duration, "checks_failed": [c for c in CHECKS if c["result"] == "FAIL"]}, indent=1))
sys.exit(0 if report["result"] == "PASS" else 1)
