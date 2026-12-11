"""Read-only browser acceptance against a genuine QNX target.

Usage: python tests/qnx_ui_check.py <base-url> [outdir]
Example: python tests/qnx_ui_check.py http://127.0.0.1:8001/?session=qnx-demo
"""
import json, os, sys
from playwright.sync_api import sync_playwright

base = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8001/?session=qnx-demo"
out = sys.argv[2] if len(sys.argv) > 2 else "reports/qnx-screens"
os.makedirs(out, exist_ok=True)
res, errors = [], []


def check(name, ok, info=""):
    res.append({"check": name, "result": "PASS" if ok else "FAIL", "info": info})
    print(("PASS " if ok else "FAIL ") + name + (f"  [{info}]" if info else ""))


with sync_playwright() as p:
    b = p.chromium.launch()
    pg = b.new_page(viewport={"width": 1920, "height": 1080})
    pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    pg.on("pageerror", lambda e: errors.append(str(e)))
    pg.goto(base + ("&" if "?" in base else "?") + "nointro", wait_until="domcontentloaded")
    pg.wait_for_selector("#go", timeout=30000)
    check("app loads from QNX target", pg.locator("#go").count() == 1)
    check("eight navigation views", pg.locator("#mainnav button[data-view]").count() == 8)
    for view in ("overview", "map", "intel", "network", "plans", "agents", "resilience", "audit"):
        pg.click(f'button[data-view="{view}"]')
        pg.wait_for_selector(f'#view-{view}:not([hidden])', timeout=10000)
        check(f"view {view} visible", pg.locator(f'#view-{view}').is_visible())
    pg.click('button[data-view="resilience"]')
    pg.wait_for_selector("#view-resilience:not([hidden])", timeout=10000)
    pg.wait_for_function(
        "() => /QNX real-time layer connected|All supervised children report up/.test(document.querySelector('#rc-banner')?.textContent || '')",
        timeout=30000,
    )
    banner = pg.inner_text("#rc-banner")
    check("Resilience banner reports a connected QNX layer", "QNX real-time layer connected" in banner, banner[:160])
    check("all supervised services report up", "All supervised children report up" in banner, banner[:160])
    pg.click('button[data-view="map"]')
    pg.wait_for_selector("#view-map:not([hidden])", timeout=10000)
    cross = pg.inner_text("#rc-cross-map")
    check("cross-view resilience banner reaches the map", bool(cross.strip()) and pg.locator("#rc-cross-map button").count() == 1, cross[:140])
    pg.click('button[data-view="resilience"]')
    pg.wait_for_selector("#view-resilience:not([hidden])", timeout=10000)
    pg.wait_for_timeout(800)
    note = pg.inner_text("#rc-health-note")
    check("health values are live QNX values", "running QNX services" in note, note)
    check("five service health cards", pg.locator("#rc-cards .rc-card").count() == 5)
    check("measured metrics rendered", pg.locator("#rc-metrics .rc-metric").count() >= 5)
    check("fault grid is present but locked without token",
          pg.locator("#rc-fault-grid button").count() >= 4 and
          all(x.is_disabled() for x in pg.locator("#rc-fault-grid button").all()))
    check("docker labels the runtime QNX 8.0", "QNX 8.0" in pg.inner_text("body"))
    pg.screenshot(path=f"{out}/qnx_resilience.png", full_page=True)
    check("no console or page errors", not errors, "; ".join(errors[:3]))
    b.close()

json.dump({"checks": res}, open(f"{out}/qnx_ui_results.json", "w"), indent=1)
sys.exit(0 if all(r["result"] == "PASS" for r in res) else 1)
