"""Headless-browser acceptance test (Playwright + Chromium) against the real server.
Usage: python tests/ui_check.py [outdir]. Writes PASS/FAIL/NOT TESTED results, screenshots and performance numbers."""
import json, os, sys, threading, time
try: sys.stdout.reconfigure(encoding="utf-8"); sys.stderr.reconfigure(encoding="utf-8")
except Exception: pass
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from http.server import ThreadingHTTPServer
from lifeline.server import Handler
from playwright.sync_api import sync_playwright

out = sys.argv[1] if len(sys.argv) > 1 else "reports/screens"
os.makedirs(out, exist_ok=True)
srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
BASE = f"http://127.0.0.1:{port}/"
res, errors, perf = [], [], {}
def check(name, ok, info=""):
    res.append((name, "PASS" if ok else "FAIL", str(info))); print(("PASS " if ok else "FAIL ") + name, info)
def skip(name, why):
    res.append((name, "NOT TESTED", why)); print("NOT TESTED " + name, why)
def watch(pg):
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" and "fonts.g" not in m.text and "ERR_" not in m.text and "Failed to load resource" not in m.text else None)
JS_ONPATH = """(args) => { const S = window.LIFELINE_TEST.state(), us = window.LIFELINE_TEST.units(); const n = id => S.geo.nodes.find(x => x.id === id);
 const d2 = (p, a, b) => { const dx = b.x - a.x, dy = b.y - a.y, l = dx*dx + dy*dy || 1; let t = ((p.x-a.x)*dx + (p.y-a.y)*dy)/l; t = Math.max(0, Math.min(1, t)); return Math.hypot(p.x-(a.x+t*dx), p.y-(a.y+t*dy)); };
 let worst = 0; for (const u of us) { let best = 1e9; const t = S.teams.find(x => x.id === u.team); const base = n(t.base); best = Math.hypot(u.x-base.x, u.y-base.y);
   for (const d of S.plan.decisions.filter(d => d.team === u.team)) for (let i = 0; i < d.route.length-1; i++) best = Math.min(best, d2(u, n(d.route[i]), n(d.route[i+1])));
   worst = Math.max(worst, best); } return worst; }"""
def set_pt(pg, t):
    pg.evaluate(f"() => {{ const u = window.LIFELINE_TEST.ui(); u.playing = false; u.mode = 'play'; u.pt = {t}; drawUnits(); }}")
def view(pg, v):
    pg.click(f'#mainnav [data-view="{v}"]'); pg.wait_for_timeout(150)
def dimmed(pg): return pg.evaluate("() => [...document.querySelectorAll('[data-ent].dim')].length")
def is_dim(pg, sel): return pg.evaluate("(s) => { const e = document.querySelector(s); return e ? e.classList.contains('dim') : null }", sel)

with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page(viewport={"width": 1920, "height": 1080}); watch(pg)
    pg.goto(BASE + "?nointro"); pg.wait_for_selector("#go")
    check("page loads, disclaimer visible, no intro with ?nointro", "Synthetic data" in pg.inner_text(".banner-syn") and not pg.is_visible("#intro"))
    pg.screenshot(path=f"{out}/01_empty_city.png")
    pg.click("#go"); pg.wait_for_selector(".mis"); pg.wait_for_timeout(600)
    S = pg.evaluate("() => window.LIFELINE_TEST.state()")
    # ---- map matches engine
    zones = pg.evaluate("() => [...document.querySelectorAll('#g3 .zone')].map(e => [e.dataset.ent, +e.dataset.x, +e.dataset.y])")
    check("map zones match engine ids and coordinates", sorted(zones) == sorted([[f"zone:{z['id']}", z["x"], z["y"]] for z in S["zones"]]))
    check("map has every engine road, shelter and team unit", pg.locator("#g1 .road").count() == len(S["geo"]["roads"]) and pg.locator("#g3 [data-ent^='shelter:']").count() == len(S["shelters"]) and pg.locator("#g4 .unit").count() == len(S["teams"]))
    routes = pg.evaluate("() => [...document.querySelectorAll('#g3 .rt:not(.ghost)')].map(e => [e.dataset.ent, e.dataset.route])")
    check("drawn routes equal engine decision routes", sorted(routes) == sorted([[f"dec:{d['id']}", ",".join(d["route"])] for d in S["plan"]["decisions"]]))
    check("bridges derived from river crossings are drawn", pg.locator("#g1 .road polyline[stroke='url(#bridge-deck)']").count() >= 3)
    pg.screenshot(path=f"{out}/02_plan_city.png")
    # ---- units on routes
    worst = 0
    for t in (0, 12, 25, 40, 55, 70, 95):
        set_pt(pg, t); worst = max(worst, pg.evaluate(JS_ONPATH, None))
    check("team units stay on their planned routes at 7 sample times", worst < 0.8, f"worst offset {worst:.3f} map units")
    moving = set()
    for t in (0, 15, 30, 50): set_pt(pg, t); moving.add(tuple(sorted((u["team"], round(u["x"]), round(u["y"])) for u in pg.evaluate("() => window.LIFELINE_TEST.units()"))))
    check("units actually move over time", len(moving) >= 3)
    # ---- playback + speed
    view(pg, "map")
    set_pt(pg, 0); pg.evaluate("() => { const u = window.LIFELINE_TEST.ui(); u.speed = 1; }"); pg.click("#tlplay"); pg.wait_for_timeout(1000); p1 = pg.evaluate("() => window.LIFELINE_TEST.ui().pt"); pg.click("#tlplay")
    set_pt(pg, 0); pg.select_option("#zspeed", "4"); pg.click("#tlplay"); pg.wait_for_timeout(1000); p4 = pg.evaluate("() => window.LIFELINE_TEST.ui().pt"); pg.click("#tlplay")
    check("simulation speed control changes playback rate", p4 > p1 * 2.5, f"1x -> {p1:.1f}, 4x -> {p4:.1f} sim-min in 1s"); pg.select_option("#zspeed", "1"); set_pt(pg, 0)
    # ---- step 2: impact
    pg.click("#go"); pg.wait_for_selector("#impact .impact.bad"); pg.wait_for_timeout(400)
    S = pg.evaluate("() => window.LIFELINE_TEST.state()")
    states = pg.evaluate("() => Object.fromEntries([...document.querySelectorAll('#g1 .road')].map(e => [e.dataset.ent, e.dataset.state]))")
    check("road states change on the map (R5 closed, R16 disputed, others open)", states["road:R5"] == "closed" and states["road:R16"] == "disputed" and states["road:R1"] == "open")
    txt = pg.evaluate("() => document.querySelector('#g3').textContent")
    check("closed/disputed roads carry non-colour markers (✕ and ?)", pg.locator("#g3 .rpin").count() >= 2 and "✕" in txt and "?" in txt)
    check("evidence pulses appear at changed locations", pg.locator("#g5 .pulse").count() >= 3)
    check("invalid decisions change status on the map", pg.locator("#g3 .rt[data-status='invalid']").count() >= 4)
    check("draft re-plan appears before approval, plan not applied", pg.locator("#g3 .rt.ghost").count() > 0 and S["plan"]["id"] == "P1" and S["approval"]["state"] != "approved" and S["draft"]["review_passed"])
    check("approval blocked while plan is affected", pg.is_disabled("#ap"))
    check("situation briefing cites evidence", pg.locator("#brief li").count() >= 3 and pg.locator("#brief [data-ev]").count() > 0)
    pg.wait_for_timeout(1500); pg.screenshot(path=f"{out}/03_impact_draft.png")
    # ---- focus mode
    base_dim = dimmed(pg); check("nothing is dimmed before focus", base_dim == 0)
    pg.locator("#g4 .unit[data-team='T1'] text").click(force=True)
    t1 = [d for d in S["plan"]["decisions"] if d["team"] == "T1"]; other = [d for d in S["plan"]["decisions"] if d["team"] != "T1" and d["zone"] not in {x["zone"] for x in t1}]
    check("focus on a team: ctx panel, team + its missions bright", pg.is_visible("#ctx") and "Team Alpha" in pg.inner_text("#ctx") and all(is_dim(pg, f"#g3 .rt[data-ent='dec:{d['id']}']") is False for d in t1) and is_dim(pg, "#g4 .unit[data-team='T1']") is False)
    check("focus on a team: unrelated routes, zones and city fade", other and all(is_dim(pg, f"#g3 .rt[data-ent='dec:{d['id']}']") for d in other) and "focus" in pg.get_attribute("#map", "class"))
    pg.screenshot(path=f"{out}/04_focus_team.png")
    view(pg, "plans")
    pg.click("[data-tab=deps]"); pg.wait_for_selector("#tabbody .nn")
    check("focus syncs to network: related nodes bright, others dim", is_dim(pg, "#tabbody .nn[data-ent='team:T1']") is False and (is_dim(pg, "#tabbody .nn[data-ent='team:T2']") is True) and pg.locator("#feed [data-ent].dim").count() > 0)
    view(pg, "map"); pg.click("#zexit"); check("exit focus button restores everything", dimmed(pg) == 0 and not pg.is_visible("#ctx"))
    pg.locator("#g1 .road[data-ent='road:R5']").click(force=True)
    dep = [d["id"] for d in S["plan"]["decisions"] if "R5" in d["edges"]]
    check("focus on a closed road: status, evidence and dependent decisions", "Road R5" in pg.inner_text("#ctx") and "closed" in pg.inner_text("#ctx") and all(d in pg.inner_text("#ctx") for d in dep) and pg.locator("#ctx .mute").count() > 0)
    check("focus on a road shows draft alternatives", pg.locator("#g3 .rt.ghost:not(.dim)").count() >= 1)
    pg.screenshot(path=f"{out}/05_focus_road.png")
    pg.locator("#g3 .zone[data-ent='zone:Z1']").click(force=True); check("clicking another element switches focus (nothing blocks interaction)", "Harbor Row" in pg.inner_text("#ctx"))
    pg.locator("#g3 [data-ent='shelter:S1']").first.click(force=True); check("focus on a shelter: capacity and missions", "Ardenmere High School" in pg.inner_text("#ctx") and "planned" in pg.inner_text("#ctx"))
    pg.keyboard.press("Escape"); check("Escape exits focus", dimmed(pg) == 0)
    view(pg, "plans"); pg.click("[data-tab=plan]"); pg.locator(".mis[data-sel]").first.click(); view(pg, "map"); check("focus on a decision from the plan list", "Decision" in pg.inner_text("#ctx") and "Valid only while" in pg.inner_text("#ctx"))
    pg.keyboard.press("Escape"); view(pg, "intel"); pg.locator("#feed [data-ev]").first.click(); view(pg, "map"); check("focus on an evidence item", "Evidence E" in pg.inner_text("#ctx")); pg.keyboard.press("Escape")
    view(pg, "plans"); pg.click("[data-tab=deps]"); pg.click("[data-agent='Validity Engine']"); view(pg, "map"); check("focus on an agent highlights what it touched", pg.locator("#g3 .rt.rel").count() >= 4 and "Validity" in pg.inner_text("#ctx")); pg.keyboard.press("Escape")
    # ---- network
    nm = pg.evaluate("() => { const m = window.LIFELINE_TEST.net(); return [m.decs.length, m.keys.length, m.reps.length, m.res.length, m.edges.length] }")
    check("network nodes/edges equal engine relations", pg.locator("#tabbody .n-dec").count() == nm[0] and pg.locator("#tabbody .n-key").count() == nm[1] and pg.locator("#tabbody .n-rep").count() == nm[2] and pg.locator("#tabbody .n-res").count() == nm[3] and pg.locator("#tabbody svg .edge").count() == nm[4], nm)
    exp = sum(len(c["affected"]) for c in S["impact"]["changes"]); hot = pg.locator("#tabbody svg .edge.hot").count()
    check("change propagates along real relations (hot edges = changed evidence -> affected decisions -> resources)", hot >= exp and hot <= exp * 4, f"{hot} hot edges, {exp} evidence->decision pairs")
    view(pg, "plans"); pg.click("#netexp"); check("network expands to full view", pg.is_visible("#netmodal") and pg.locator("#netbody .nn").count() > 30); pg.screenshot(path=f"{out}/06_network.png"); pg.keyboard.press("Escape"); check("Escape closes network view", not pg.is_visible("#netmodal"))
    # ---- steps 3-5
    pg.click("#go"); pg.wait_for_function("() => { const n = window.LIFELINE_TEST.state().meta.next; return n && n.id === 4; }")
    pg.click("#go"); pg.wait_for_selector("#impact .impact.ok")
    S2 = pg.evaluate("() => window.LIFELINE_TEST.state()")
    check("re-plan applied only after explicit action, approval still pending", S2["plan"]["version"] == 2 and S2["approval"]["state"] == "pending")
    pg.click("#go"); pg.wait_for_selector("text=Shelter load"); pg.screenshot(path=f"{out}/07_compare.png")
    check("compare view shows kept, removed (with reasons), added and priority-insertion trade-off", all(t in pg.inner_text("#tabbody") for t in ("Removed", "Kept", "Added", "rescheduled")))
    # ---- approve -> units follow the new plan
    pg.check("#ack"); pg.fill("#note", "UI acceptance test"); pg.click("#ap"); pg.wait_for_selector("text=Approved")
    check("after human approval teams start moving on the new plan", pg.evaluate("() => window.LIFELINE_TEST.ui().playing === true"))
    pg.wait_for_timeout(2200); pg.evaluate("() => { window.LIFELINE_TEST.ui().playing = false; }")
    check("units follow the NEW plan's routes", pg.evaluate(JS_ONPATH, None) < 0.8 and pg.evaluate("() => window.LIFELINE_TEST.state().plan.version") == 2)
    pg.screenshot(path=f"{out}/08_approved_moving.png")
    # ---- history
    view(pg, "map")
    pg.click("[data-mode=hist]"); pg.locator("#tl").evaluate("e => { e.value = 40; e.dispatchEvent(new Event('input')); }"); pg.wait_for_selector("#hbanner:visible"); pg.wait_for_timeout(300)
    st40 = pg.evaluate("() => document.querySelector(\"#g1 .road[data-ent='road:R5']\").dataset.state")
    check("historical replay rebuilds the past (T+40: R5 open, plan P1)", st40 == "open" and "P1" in pg.inner_text("#hbanner")); pg.screenshot(path=f"{out}/09_history.png")
    pg.click("#live"); check("back to live restores the present", pg.evaluate("() => document.querySelector(\"#g1 .road[data-ent='road:R5']\").dataset.state") == "closed"); pg.click("[data-mode=play]")
    # ---- zoom / pan / reset / fullscreen
    vb0 = pg.evaluate("() => window.LIFELINE_TEST.vb()"); box = pg.locator("#map").bounding_box()
    pg.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2); pg.mouse.wheel(0, -300); pg.wait_for_timeout(200); vb1 = pg.evaluate("() => window.LIFELINE_TEST.vb()")
    pg.click("#zin"); vb2 = pg.evaluate("() => window.LIFELINE_TEST.vb()")
    check("zoom (wheel and button) narrows the view", vb1["w"] < vb0["w"] and vb2["w"] < vb1["w"])
    pg.mouse.move(box["x"] + 200, box["y"] + 200); pg.mouse.down(); pg.mouse.move(box["x"] + 320, box["y"] + 260, steps=6); pg.mouse.up(); vb3 = pg.evaluate("() => window.LIFELINE_TEST.vb()")
    check("drag pans the map", abs(vb3["x"] - vb2["x"]) > 5 or abs(vb3["y"] - vb2["y"]) > 5); pg.click("#zreset"); check("reset view restores the full city", pg.evaluate("() => window.LIFELINE_TEST.vb()") == vb0)
    try:
        pg.click("#zfull"); pg.wait_for_timeout(400); fs = pg.evaluate("() => !!document.fullscreenElement")
        if fs:
            check("fullscreen map", True, "fullscreen entered")
            pg.evaluate("() => document.exitFullscreen()"); pg.wait_for_timeout(400)
        else:
            skip("fullscreen map", "headless Chromium refused fullscreen; button exists and calls requestFullscreen")
    except Exception as e: skip("fullscreen map", str(e)[:80])
    try:
        pg.evaluate("() => document.fullscreenElement && document.exitFullscreen ? document.exitFullscreen() : null")
        pg.wait_for_timeout(250)
    except Exception:
        pass
    # ---- lite + reduced motion
    full = pg.evaluate("() => document.querySelectorAll('#g2 *').length"); pg.click("#zlite"); pg.wait_for_timeout(300); lite = pg.evaluate("() => document.querySelectorAll('#g2 *').length")
    check("Lite mode removes shadows, trees and details", lite < full * .75, f"{full} -> {lite} scene elements"); pg.click("#zlite")
    anim_on = pg.evaluate("() => getComputedStyle(document.querySelector('#g3 .route.flow') || document.body).animationName")
    pg.click("#zmotion"); anim_off = pg.evaluate("() => getComputedStyle(document.querySelector('#g3 .route.flow') || document.body).animationName")
    check("Reduce motion disables animation", "flow" in anim_on and anim_off == "none" and pg.evaluate("() => document.documentElement.classList.contains('rm')")); pg.click("#zmotion")
    # ---- performance (software-rendered headless Chromium; numbers are indicative only)
    set_pt(pg, 0); pg.evaluate("() => { const u = window.LIFELINE_TEST.ui(); u.speed = 1; u.mode = 'play'; u.pt = 0; u.playing = true; u.lastTs = 0; requestAnimationFrame(tick); }")
    fps = pg.evaluate("() => new Promise(r => { let n = 0, t0 = performance.now(); const f = () => { n++; if (performance.now() - t0 > 2500) r(n / ((performance.now() - t0) / 1000)); else requestAnimationFrame(f); }; f(); })")
    mem = pg.evaluate("() => performance.memory ? Math.round(performance.memory.usedJSHeapSize / 1048576) : null")
    perf.update({"fps_during_playback_1920x1080_software_render": round(fps, 1), "js_heap_mb": mem, "dom_nodes": pg.evaluate("() => document.getElementsByTagName('*').length"),
                 "svg_scene_elements": pg.evaluate("() => document.querySelectorAll('#map *').length"), "static_city_elements": full})
    check("playback stays interactive (>= 20 fps, heap < 150 MB, software-rendered)", fps >= 20 and (mem is None or mem < 150), perf)
    pg.evaluate("() => { window.LIFELINE_TEST.ui().playing = false; }")
    # ---- responsive screenshots
    for w, h, name in ((1920, 1080, "10_desktop_1920"), (1366, 768, "11_laptop_1366"), (1024, 768, "12_tablet_1024"), (768, 1024, "13_tablet_768"), (390, 844, "14_phone_390")):
        pg.set_viewport_size({"width": w, "height": h}); pg.wait_for_timeout(350)
        ov = pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 2"); mb = pg.locator("#map").bounding_box()
        check(f"layout at {w}x{h}: no horizontal overflow, map visible", ov and mb["height"] > 200 and mb["width"] > min(300, w * .8), f"map {mb['width']:.0f}x{mb['height']:.0f}"); pg.screenshot(path=f"{out}/{name}.png")
    pg.set_viewport_size({"width": 1920, "height": 1080})
    pg.click("#reset"); pg.wait_for_selector("text=No plan yet"); check("reset returns to the empty city", pg.locator(".mis").count() == 0)
    b.close()

    # ---- autoplay with intro (fresh browser context)
    b = p.chromium.launch(); pg2 = b.new_page(viewport={"width": 1920, "height": 1080}); watch(pg2)
    pg2.goto(BASE); pg2.wait_for_selector("#intro:visible"); check("first visit shows the intro", "When reality changes" in pg2.inner_text(".intro-copy") and pg2.locator("#introgo").count() == 1); pg2.screenshot(path=f"{out}/00_intro.png")
    pg2.click("#introgo"); pg2.wait_for_selector("#caption:visible"); pg2.wait_for_selector("#caption:has-text('Your turn')", timeout=90000); pg2.wait_for_timeout(300)
    S3 = pg2.evaluate("() => window.LIFELINE_TEST.state()")
    check("autoplay runs the whole real scenario and stops for human approval", S3["plan"]["version"] == 2 and S3["approval"]["state"] == "pending" and "Your turn" in pg2.inner_text("#caption"))
    check("autoplay approval of P1 is labelled as simulated in the ledger", any("Autoplay demo" in json.dumps(e["data"]) for e in S3["ledger"]["entries"]))
    pg2.screenshot(path=f"{out}/15_after_autoplay.png"); b.close()

    # ---- reduced-motion preference + Gemini unreachable (connection refused) -> app keeps working
    os.environ["LIFELINE_EXTRACTOR"] = "gemini"; os.environ["GEMINI_API_KEY"] = "fake-key-for-test"; os.environ["GEMINI_ENDPOINT"] = "http://127.0.0.1:9/{model}"
    b = p.chromium.launch(); ctx = b.new_context(viewport={"width": 1500, "height": 900}, reduced_motion="reduce"); pg3 = ctx.new_page(); watch(pg3)
    pg3.goto(BASE + "?nointro"); pg3.wait_for_selector("#go")
    check("prefers-reduced-motion is honoured at load", pg3.evaluate("() => document.documentElement.classList.contains('rm')"))
    for step in range(1, 6):
        pg3.wait_for_function(f"() => {{ const n = window.LIFELINE_TEST.state().meta.next; return n && n.id === {step}; }}", timeout=60000)
        pg3.click("#go")
        pg3.wait_for_function(f"() => {{ const n = window.LIFELINE_TEST.state().meta.next; return n === null || n.id > {step}; }}", timeout=120000)
    pg3.wait_for_function("() => window.LIFELINE_TEST.state().meta.next === null", timeout=60000); pill = pg3.inner_text("#pills")
    check("Gemini failure: app completes the scenario and says so", "unreachable" in pill and pg3.locator("#g3 .rt").count() > 8, pill[-70:].replace("\n", " "))
    pg3.screenshot(path=f"{out}/16_gemini_down.png"); b.close()
    for k in ("LIFELINE_EXTRACTOR", "GEMINI_API_KEY", "GEMINI_ENDPOINT"): os.environ.pop(k, None)
check("no console or page errors in any session", not errors, "; ".join(errors[:3]))
srv.shutdown(); srv.server_close()
json.dump({"checks": [{"check": n, "result": r, "info": i} for n, r, i in res], "performance": perf}, open(f"{out}/ui_results.json", "w"), indent=1)
sys.exit(0 if all(r != "FAIL" for _, r, _ in res) else 1)
