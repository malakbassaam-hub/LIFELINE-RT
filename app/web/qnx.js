"use strict";
/* QNX real-time dock: additive overlay. It shows measured state; recovery verification lives in the Resilience Center. */
(() => {
  const SID = (() => { try { return new URLSearchParams(location.search).get("session") || localStorage.getItem("lifeline-session") || "default"; } catch (e) { return "default"; } })();
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dock = document.createElement("div"); dock.id = "qdock"; dock.hidden = true;
  document.body.appendChild(dock);
  let open = false, last = null, seenPid = null, changed = null;
  const f1 = x => (typeof x === "number" ? x.toFixed(1) : "-");
  const gotoResilience = () => {
    if (window.LIFELINE_TEST && window.LIFELINE_TEST.setView) window.LIFELINE_TEST.setView("resilience");
  };

  async function get() {
    try { const r = await fetch("/api/qnx", { headers: { "X-Session": SID }, cache: "no-store" }); return r.ok ? await r.json() : null; } catch (e) { return null; }
  }
  function render() {
    const q = last;
    if (!q || !q.enabled) { dock.hidden = true; return; }
    dock.hidden = false;
    const s = q.services || {}, g = s.gov || {}, b = s.bus || {}, u = s.sup || {}, e = q.engine || {};
    const kids = (u.children || []);
    const down = kids.filter(c => c.state !== "up").length;
    const genuine = q.platform === "QNX";
    const miss = (g.stages || []).reduce((a, x) => a + x.misses, 0);
    dock.className = down || !genuine ? "warn" : (miss ? "warn" : "ok");
    const tab = `<button class="qtab" id="qtog" aria-expanded="${open}"><span class="dot"></span>${genuine ? "QNX 8.0" : "HOST-MOCK"} real-time - ${kids.length - down}/${kids.length} up</button>`;
    let p = "";
    if (open) {
      const rp = e.last_replay;
      p = `<div class="qpanel" role="dialog" aria-label="QNX real-time layer">
        <h3>QNX real-time layer</h3>
        ${genuine ? "" : `<div class="note bad"><b>Not running on QNX.</b> This is the host test double; timings below are not QNX measurements.</div>`}
        ${changed ? `<div class="note">Engine PID changed (${esc(changed)}). A restart is not a verified recovery: open the Resilience Center to see whether the supervisor observed readiness.</div>` : ""}
        <button type="button" class="qlink" data-res>Open Resilience Center</button>
        ${rp ? `<div class="note ${rp.verified ? "ok" : "bad"}">Journal replay: ${rp.entries} entries in ${rp.ms} ms - ledger head ${rp.verified ? "<b>verified identical</b>" : "<b>MISMATCH</b>"}</div>` : ""}
        <table><tr><th>Process</th><th>State</th><th>PID</th><th>Restarts</th><th>Recovery</th></tr>
          ${kids.map(c => `<tr><td>${esc(c.name)}</td><td>${esc(c.state)}</td><td>${c.pid}</td><td>${c.restarts}</td><td>${c.restarts ? f1(c.last_recovery_ms) + " ms" : "-"}</td></tr>`).join("")}</table>
        <h3>Governor</h3>
        <div class="mute">${g.tick_hz ?? "-"} Hz timer pulses | priority ${g.priority ?? "-"} | jitter avg ${f1(g.jitter_us && g.jitter_us.avg)} / p99 ${f1(g.jitter_us && g.jitter_us.p99)} / max ${f1(g.jitter_us && g.jitter_us.max)} us</div>
        <div class="mute">engine heartbeat age ${f1(g.heartbeat && g.heartbeat.age_ms)} ms | stalls reported ${g.heartbeat ? g.heartbeat.stalls_reported : "-"}</div>
        <table><tr><th>Stage</th><th>n</th><th>last</th><th>budget</th><th>miss</th></tr>
          ${(g.stages || []).map(x => `<tr><td>${esc(x.name)}</td><td>${x.count}</td><td>${f1(x.last_us / 1000)} ms</td><td>${f1(x.budget_us / 1000)} ms</td><td>${x.misses + x.inflight_overruns}</td></tr>`).join("") || `<tr><td colspan=5 class="mute">no stages yet</td></tr>`}</table>
        <h3>Journal bus</h3>
        <div class="mute">${b.entries ?? "-"} entries held in a separate process | engine mirror ${e.journal_mirror} | ${e.journal_in_sync ? "in sync" : "resyncing"}</div>
        <div class="mute">Fault injection is token-gated in the Resilience Center; this dock never sends signals.</div>
      </div>`;
    }
    dock.innerHTML = p + tab;
    dock.querySelector("#qtog").onclick = () => { open = !open; render(); };
    const go = dock.querySelector("[data-res]"); if (go) go.onclick = gotoResilience;
  }
  async function tick() {
    const q = await get();
    if (q && q.enabled && q.engine) {
      if (seenPid && q.engine.pid !== seenPid) changed = `${seenPid} -> ${q.engine.pid}`;
      seenPid = q.engine.pid;
    }
    last = q; render();
  }
  tick(); setInterval(tick, 1500);
})();
