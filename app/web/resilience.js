/* Resilience Center. Reads only /api/resilience and the supervisor's own event ring.
 * It never invents recovery: "verified" requires supervisor readiness after a restart. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const TOKEN_KEY = "lifeline-fault-token";
  const FAULTS = [
    { svc: "engine", name: "Kill engine", note: "SIGKILL -> supervisor restarts", hot: true },
    { svc: "engine_hang", name: "Hang engine", note: "SIGSTOP -> governor watchdog", hot: true },
    { svc: "bus", name: "Kill bus", note: "SIGKILL -> journal replay path", hot: false },
    { svc: "bus_hang", name: "Hang bus", note: "SIGSTOP -> supervisor IPC health", hot: false },
    { svc: "governor", name: "Kill governor", note: "SIGKILL -> watchdog restarts", hot: false },
    { svc: "governor_hang", name: "Hang governor", note: "SIGSTOP -> supervisor IPC health", hot: false },
    { svc: "rm", name: "Kill resource mgr", note: "SIGKILL -> status device restarts", hot: false }
  ];
  const KIND = {
    supervisor_started: "supervisor started", fault_injected: "fault injected", fault_detected: "fault detected",
    watchdog_triggered: "governor watchdog", health_check_failed: "IPC health check failed",
    restart_scheduled: "restart scheduled", process_restarted: "process restarted",
    recovery_completed: "recovery completed", given_up: "restart limit reached"
  };
  const state = { data: null, busy: false, timer: null, prev: {}, token: "", lastFault: {}, focus: null, prevTimeline: {}, openSeq: null, fault: null, pendingFault: null };

  try { state.token = sessionStorage.getItem(TOKEN_KEY) || ""; } catch (e) { state.token = ""; }

  const val = (v, unit = "") => (v === null || v === undefined || v === "" ? "-" : `${v}${unit}`);
  const ms = v => (v === null || v === undefined ? "-" : `${Number(v).toFixed(v >= 100 ? 0 : 1)} ms`);
  const num = v => (v === null || v === undefined ? "-" : Number(v).toLocaleString());

  function setBanner(cls, badge, html) {
    const el = $("#rc-banner");
    if (!el) return;
    el.className = `rc-banner ${cls}`;
    el.innerHTML = `<span class="rc-badge">${esc(badge)}</span><p>${html}</p>`;
  }

  function setCross(cls, text) {
    ["rc-cross-map", "rc-cross-network", "rc-cross-audit"].forEach(id => {
      const el = document.getElementById(id);
      if (!el) return;
      el.className = `rc-cross ${cls}`;
      el.innerHTML = `<span class="rc-cross-dot" aria-hidden="true"></span><span>${text}</span>` +
        `<button type="button" data-goto="resilience">Resilience Center</button>`;
      el.hidden = false;
    });
  }

  function normState(o) {
    if (!o || o === undefined || o === null) return "unavailable";
    if (o.up === false) return "failed";
    const s = o.state;
    if (s === "up") return "up";
    if (s === "starting" || s === "backoff") return "recovering";
    if (s === "down" || s === "given_up" || s === "gone") return "failed";
    if (s) return "unknown";
    return o.up === true ? "up" : "unknown";
  }
  function nodeStates(d) {
    const svc = d.services || {};
    const sup = svc.sup || {};
    const kids = Array.isArray(sup.children) ? sup.children : [];
    const by = Object.fromEntries(kids.map(c => [c.name, c]));
    return {
      supervisor: sup.up === false ? "failed" : (sup.children ? "up" : "unknown"),
      bus: svc.bus ? (svc.bus.up === false ? "failed" : "up") : "unavailable",
      governor: svc.gov ? (svc.gov.up === false ? "failed" : "up") : "unavailable",
      rm: normState(by.rm), engine: normState(by.engine), children: kids
    };
  }
  function selectArchNode(name) {
    if (state.focus === name) { state.focus = null; return; }
    state.focus = name;
  }

  function eventsOf(d) {
    const ev = (d.timeline && Array.isArray(d.timeline.events)) ? d.timeline.events.slice() : [];
    return ev.sort((a, b) => Number(a.seq || 0) - Number(b.seq || 0));
  }

  function faultContext(d) {
    const ev = eventsOf(d);
    let fi = -1;
    for (let i = ev.length - 1; i >= 0; i--) {
      if (ev[i].kind === "fault_injected") { fi = i; break; }
    }
    if (fi < 0) return { service: null, events: ev };
    const fault = ev[fi];
    const after = ev.slice(fi + 1);
    const detect = after.find(e => ["watchdog_triggered", "health_check_failed", "fault_detected"].includes(e.kind));
    const restart = after.find(e => e.kind === "process_restarted");
    const ready = after.find(e => e.kind === "recovery_completed");
    const rep = d.engine_replay && Number(d.engine_replay.at) >= Number(fault.at) && d.engine_replay.verified ? d.engine_replay : null;
    const phase = ready ? "verified" : restart ? "restarting" : detect ? "detected" : "fault";
    const service = String(fault.service || "").replace(/_hang$/, "");
    const faultAge = Number(fault.age_ms != null ? fault.age_ms : 0);
    const readyAge = ready ? Number(ready.age_ms != null ? ready.age_ms : 0) : null;
    const focus = faultAge < 45000 && (!ready || readyAge < 9000);
    const timing = {
      detectionMs: detect ? Math.max(0, Math.round((Number(detect.at) - Number(fault.at)) * 1000)) : null,
      restartReadyMs: ready && ready.ms != null ? Number(ready.ms) : null,
      replayMs: rep ? Number(rep.ms) : null,
      completeMs: rep ? Math.max(0, Math.round((Number(rep.at) - Number(fault.at)) * 1000)) : null,
      readyMs: ready ? Math.max(0, Math.round((Number(ready.at) - Number(fault.at)) * 1000)) : null
    };
    return { service, phase, focusService: focus ? service : null, fault, detect, restart, ready, rep, timing, events: ev };
  }

  function decorateArch() {
    document.querySelectorAll("#rc-arch .rc-node").forEach(g => {
      g.setAttribute("tabindex", "0");
      if (!g.getAttribute("role")) g.setAttribute("role", "button");
      if (!g.getAttribute("aria-label")) g.setAttribute("aria-label", `Architecture focus: ${g.dataset.node}`);
      g.addEventListener("keydown", e => {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectArchNode(g.dataset.node); }
      });
    });
  }

  function applyArchitecture(d) {
    const panel = document.querySelector(".rc-arch-panel");
    if (panel) panel.classList.toggle("is-disabled", d.enabled === false);
    const ns = nodeStates(d);
    const animate = !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const adj = {};
    document.querySelectorAll("#rc-arch .rc-node").forEach(g => { adj[g.dataset.node] = new Set(); });
    document.querySelectorAll("#rc-arch [data-edge]").forEach(p => {
      const parts = String(p.dataset.edge || "").split("-");
      if (parts.length === 2) {
        if (adj[parts[0]]) adj[parts[0]].add(parts[1]);
        if (adj[parts[1]]) adj[parts[1]].add(parts[0]);
      }
    });
    const focusSet = () => {
      if (!state.focus) return null;
      const s = new Set([state.focus]);
      const stack = [state.focus];
      while (stack.length) {
        const n = stack.pop();
        (adj[n] || new Set()).forEach(m => { if (!s.has(m)) { s.add(m); stack.push(m); } });
      }
      return s;
    };
    const fs = focusSet();
    const fc = state.fault || {};
    const pending = state.pendingFault && (!fc.service || fc.phase !== "verified") ? state.pendingFault : null;
    let faultSvc = fc.focusService || pending || null;
    if (state.focus && fc.phase === "verified" && !pending) faultSvc = null;
    const faultSet = (() => {
      if (!faultSvc) return null;
      const set = new Set([faultSvc]);
      const stack = [faultSvc];
      while (stack.length) {
        const n = stack.pop();
        (adj[n] || new Set()).forEach(m => { if (!set.has(m)) { set.add(m); stack.push(m); } });
      }
      return set;
    })();
    document.querySelectorAll("#rc-arch .rc-node").forEach(g => {
      const name = g.dataset.node;
      const st = ns[name] || "unknown";
      const was = state.prev[name];
      g.classList.remove("is-up", "is-down", "is-recovering", "is-verified", "is-focus", "is-related", "is-dim",
        "is-fault-focus", "is-fault-related", "is-fault-dim", "is-fault-failing", "is-fault-restarting", "is-fault-verified");
      if (st !== "unknown") g.classList.add(`is-${st}`);
      if (name === "supervisor" && st === "up") g.classList.add("is-verified");
      if (animate && was && was !== st && st !== "unknown") {
        g.classList.remove("is-changed"); void g.offsetWidth; g.classList.add("is-changed");
        setTimeout(() => g.classList.remove("is-changed"), 950);
      }
      if (faultSvc) {
        if (name === faultSvc) g.classList.add("is-fault-focus");
        else if (faultSet && faultSet.has(name)) g.classList.add("is-fault-related");
        else g.classList.add("is-fault-dim");
        if (name === faultSvc) {
          if (fc.phase === "verified") g.classList.add("is-fault-verified");
          else if (fc.phase === "restarting") g.classList.add("is-fault-restarting");
          else g.classList.add("is-fault-failing");
        }
      } else if (state.focus) {
        if (name === state.focus) g.classList.add("is-focus");
        else if (fs && fs.has(name)) g.classList.add("is-related");
        else g.classList.add("is-dim");
      }
    });
    state.prev = ns;
    const gov = (d.services || {}).gov || {};
    const hb = gov.heartbeat || {};
    const hbAlive = hb.engine_seen && Number(hb.age_ms) >= 0 && Number(hb.age_ms) < 2500;
    const edge = (id, on, stalled) => {
      const p = document.querySelector(`#rc-arch [data-edge="${id}"]`);
      if (!p) return;
      p.classList.toggle("is-active", !!on);
      p.classList.toggle("is-stalled", !!stalled);
    };
    edge("sup-bus", ns.bus === "up");
    edge("sup-gov", ns.governor === "up");
    edge("sup-rm", ns.rm === "up");
    edge("sup-engine", ns.engine === "up");
    edge("gov-engine", hbAlive, ns.engine !== "up" || !hbAlive);
    edge("engine-bus", ns.bus === "up" && ns.engine === "up");
    edge("gov-sup", ns.governor === "up" && Number(hb.stalls_reported || 0) > 0);
    document.querySelectorAll("#rc-arch [data-edge]").forEach(p => {
      const parts = String(p.dataset.edge || "").split("-");
      if (parts.length !== 2) return;
      const onPath = !!faultSet && faultSet.has(parts[0]) && faultSet.has(parts[1]);
      p.classList.toggle("is-fault-path", onPath);
      if (fs && !faultSvc) {
        const on = fs.has(parts[0]) && fs.has(parts[1]);
        p.classList.toggle("is-edge-on", on);
        p.classList.toggle("is-edge-off", !on);
      } else {
        p.classList.remove("is-edge-on", "is-edge-off");
      }
    });
    const lg = $("#rc-arch-legend");
    if (lg) lg.textContent = d.platform === "QNX" ? "QNX target" : (d.platform ? `${d.platform} (test double)` : "not connected");
    const ph = $("#rc-arch-state");
    if (ph) {
      if (d.enabled === false) ph.innerHTML = `<span class="is-warn"><b>QNX layer unavailable.</b></span> No supervised process state is being claimed.`;
      else if (pending && !fc.service) ph.innerHTML = `<span class="is-fault"><b>${esc(pending)} recovery in progress.</b></span> The supervisor accepted the fault; it is restarting the process. No recovery is claimed until readiness and journal replay verify.`;
      else if (!fc.service) ph.innerHTML = `<b>All supervised processes up.</b> No fault is active; select any node to trace its dependencies.`;
      else if (fc.phase === "verified") {
        const rep = fc.rep ? ` Journal replay ${ms(fc.timing.replayMs)}; ledger hash verified.` : "";
        const label = fc.focusService ? `${esc(fc.service)} verified ready.` : `Last verified recovery: ${esc(fc.service)}.`;
        ph.innerHTML = `<span class="is-ok"><b>${label}</b></span> Restart readiness ${ms(fc.timing.restartReadyMs)}; complete fault-to-verified ${ms(fc.timing.completeMs)}.${rep}`;
      } else if (fc.phase === "restarting") {
        ph.innerHTML = `<span class="is-warn"><b>${esc(fc.service)} restarted.</b></span> Supervisor is polling readiness; recovery is not claimed yet.`;
      } else if (fc.phase === "detected") {
        ph.innerHTML = `<span class="is-fault"><b>${esc(fc.service)} fault detected.</b></span> Watchdog detection ${ms(fc.timing.detectionMs)}; supervisor is restarting the process.`;
      } else {
        ph.innerHTML = `<span class="is-fault"><b>${esc(fc.service)} fault accepted.</b></span> Waiting for watchdog detection and restart.`;
      }
    }
  }

  function healthCards(d) {
    const svc = d.services || {};
    const sup = svc.sup || {};
    const kids = Array.isArray(sup.children) ? sup.children : [];
    const by = Object.fromEntries(kids.map(c => [c.name, c]));
    const cards = [];
    const cardState = o => {
      if (d.enabled === false) return ["unavailable", "unavailable"];
      if (!o) return ["unavailable", "not reported"];
      if (o.up === false || o.state === "down" || o.state === "given_up") return ["failed", "failed"];
      if (o.state === "starting" || o.state === "backoff") return ["recovering", "recovering"];
      if (o.state === "up") return ["up", "up"];
      if (o.state) return ["unknown", String(o.state)];
      return ["up", "up"];
    };
    const add = (name, title, o, rows) => {
      const [st, label] = cardState(o);
      cards.push(`<article class="rc-card is-${esc(st)}"><h3>${esc(title)}</h3>
        <span class="rc-state"><i aria-hidden="true"></i>${esc(label)}${o && o.up === false && o.error ? ` | ${esc(o.error)}` : ""}</span>
        <dl>${rows.map(([k, v]) => `<dt>${esc(k)}</dt><dd>${v}</dd>`).join("")}</dl></article>`);
    };
    add("supervisor", "supervisor", sup, [
      ["uptime", val(sup.uptime_s != null ? Number(sup.uptime_s).toFixed(0) : null, " s")],
      ["priority", sup.priority != null ? `${sup.priority}${sup.rt_priority_applied ? " | QNX granted" : " | not granted"}` : "-"],
      ["faults", sup.faults_enabled ? "armed + token" : "disabled"],
      ["IPC health fails", `bus ${val(sup.health_fails && sup.health_fails[0])} | gov ${val(sup.health_fails && sup.health_fails[1])}`]
    ]);
    add("governor", "governor / watchdog", svc.gov, (() => {
      const hb = (svc.gov || {}).heartbeat || {};
      return [
        ["heartbeat age", hb.engine_seen ? ms(hb.age_ms) : "engine not seen"],
        ["stalls reported", val(hb.stalls_reported)],
        ["last stall", hb.last_stall_age_ms != null && Number(hb.last_stall_age_ms) >= 0 ? `${ms(hb.last_stall_age_ms)} ago` : "none this run"],
        ["jitter p99", svc.gov && svc.gov.jitter_us ? `${Number(svc.gov.jitter_us.p99).toFixed(1)} us` : "-"],
        ["deadline misses", (svc.gov && svc.gov.stages || []).length ? String((svc.gov && svc.gov.stages || []).reduce((a, x) => a + Number(x.misses || 0) + Number(x.inflight_overruns || 0), 0)) : "-"]
      ];
    })());
    add("bus", "bus / journal", svc.bus, [
      ["journal entries", val(svc.bus && svc.bus.entries)],
      ["bytes", svc.bus && svc.bus.bytes != null ? `${num(svc.bus.bytes)} / ${num(svc.bus.bytes_cap)}` : "-"],
      ["appends", val(svc.bus && svc.bus.appends)],
      ["service p99", svc.bus && svc.bus.service_us ? `${Number(svc.bus.service_us.p99).toFixed(1)} us` : "-"]
    ]);
    add("rm", "resource manager", by.rm, [
      ["state", esc(by.rm && by.rm.state || "-")],
      ["restarts", val(by.rm && by.rm.restarts)],
      ["last recovery", ms(by.rm && by.rm.last_recovery_ms)],
      ["device", "/dev/lifeline/status"]
    ]);
    add("engine", "decision engine", by.engine, [
      ["state", esc(by.engine && by.engine.state || "-")],
      ["restarts", val(by.engine && by.engine.restarts)],
      ["last recovery", ms(by.engine && by.engine.last_recovery_ms)],
      ["stall kills", val(by.engine && by.engine.stall_kills)]
    ]);
    const box = $("#rc-cards");
    if (box) box.innerHTML = cards.join("");
    const note = $("#rc-health-note");
    if (note) note.textContent = d.platform === "QNX"
      ? "Values are read from the running QNX services."
      : "HOST-MOCK: IPC and readiness are simulated by the test double; this is not QNX evidence.";
  }

  function metrics(d) {
    if (d.enabled === false) {
      const off = ["uptime", "restarts", "max recovery", "ledger replay", "watchdog stalls", "QNX RT priority"];
      const box = $("#rc-metrics");
      if (box) box.innerHTML = off.map(k => `<div class="rc-metric is-unavailable"><div class="k">${esc(k)}</div><div class="v">-</div><div class="s">QNX layer unavailable</div></div>`).join("");
      return;
    }
    const svc = d.services || {};
    const sup = svc.sup || {};
    const gov = svc.gov || {};
    const bus = svc.bus || {};
    const kids = Array.isArray(sup.children) ? sup.children : [];
    const restarts = kids.reduce((a, c) => a + Number(c.restarts || 0), 0);
    const maxRec = kids.reduce((a, c) => Math.max(a, Number(c.max_recovery_ms || 0)), 0);
    const rep = d.engine_replay;
    const stall = gov.heartbeat && Number(gov.heartbeat.stalls_reported || 0) || 0;
    const metrics = [
      ["uptime", sup.uptime_s != null ? `${Number(sup.uptime_s).toFixed(0)} s` : "-", "supervisor process", !sup.uptime_s && sup.uptime_s !== 0],
      ["restarts", restarts ? num(restarts) : "0", "supervised children", false],
      ["max recovery", maxRec ? ms(maxRec) : "-", "supervisor readiness", !maxRec],
      ["ledger replay", rep ? `${num(rep.entries)} entries` : "unavailable", rep ? (rep.verified ? "hash verified" : `mismatch ${rep.mismatches.length}`) : "unavailable", !rep],
      ["watchdog stalls", num(stall), "governor, this run", false],
      ["QNX RT priority", svc.sup && svc.sup.rt_priority_applied ? "granted" : "not measured", "SCHED_FIFO request", !(svc.sup && svc.sup.priority != null)]
    ];
    const box = $("#rc-metrics");
    if (box) box.innerHTML = metrics.map(([k, v, s, u]) =>
      `<div class="rc-metric${u ? " is-unavailable" : ""}"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div><div class="s">${esc(s)}</div></div>`).join("");
  }

  function timeline(d) {
    const ev = (d.timeline && Array.isArray(d.timeline.events)) ? d.timeline.events.slice() : [];
    ev.sort((a, b) => Number(a.seq || 0) - Number(b.seq || 0));
    const show = ev.slice(-20);
    const box = $("#rc-timeline");
    const count = $("#rc-timeline-count");
    if (count) count.textContent = `${show.length} event${show.length === 1 ? "" : "s"}${ev.length > show.length ? " · latest" : ""}`;
    if (!box) return;
    if (d.timeline && d.timeline.error) { box.innerHTML = `<li class="rc-empty">${esc(d.timeline.error)}</li>`; return; }
    if (!show.length) { box.innerHTML = `<li class="rc-empty">${d.enabled === false ? "QNX supervisor is not connected; no timeline events." : "No supervisor event recorded in this process yet."}</li>`; return; }
    const seen = state.prevTimeline;
    state.prevTimeline = {};
    show.forEach(e => { state.prevTimeline[String(e.seq)] = true; });
    box.innerHTML = show.map(e => {
      const k = String(e.kind || "");
      const cls = k.includes("fault") ? "is-fault" : k.includes("recovery") ? "is-recovery" : k.includes("health") ? "is-health" : "";
      const isNew = !seen[String(e.seq)];
      const isRec = k === "recovery_completed";
      let t = "-";
      try { t = new Date(Number(e.at) * 1000).toLocaleTimeString([], { hour12: false }); } catch (err) { }
      const liCls = [cls, isNew ? "is-new" : "", isRec ? "is-rec" : ""].filter(Boolean).join(" ");
      return `<li class="${liCls}" data-seq="${esc(e.seq)}"><time datetime="${esc(t)}">${esc(t)}</time>
        <span><b>${esc(KIND[k] || k || "event")}</b> | ${esc(e.service || "-")}<br>${esc(e.detail || "")}</span>
        <span class="rc-seq">#${esc(e.seq)}${e.ms ? ` | ${ms(e.ms)}` : ""}</span>
        <div class="rc-tl-detail">seq ${esc(e.seq)} · service ${esc(e.service || "-")} · kind ${esc(k || "event")}${e.ms ? ` · ${ms(e.ms)}` : ""}</div></li>`;
    }).join("");
    box.querySelectorAll("li").forEach(li => {
      li.tabIndex = 0;
      li.setAttribute("role", "button");
      li.setAttribute("aria-label", `Supervisor event ${li.dataset.seq}`);
      li.addEventListener("click", () => {
        li.classList.toggle("is-open");
        state.openSeq = li.classList.contains("is-open") ? li.dataset.seq : null;
      });
      li.addEventListener("keydown", ev => {
        if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); li.click(); }
      });
    });
    box.scrollTop = box.scrollHeight;
  }

  function proof(d) {
    const box = $("#rc-proof");
    const badge = $("#rc-proof-badge");
    if (!box) return;
    const fc = state.fault || {};
    if (!fc.service) {
      box.innerHTML = `<div class="rc-proof-item is-pending"><div class="k">last verified recovery</div><div class="v">none this run</div><div class="s">A restart alone is not recovery; the supervisor must observe readiness.</div></div>`;
      if (badge) { badge.className = "rc-proof-badge"; badge.textContent = "no restart yet"; }
      return;
    }
    const t = fc.timing || {};
    const rep = fc.rep;
    const dur = v => v == null ? "-" : (Number(v) >= 1000 ? `${(Number(v) / 1000).toFixed(2)} s` : ms(v));
    const phase = fc.phase === "verified" ? (fc.focusService ? "verified" : "last verified") : "in recovery";
    if (badge) {
      badge.className = `rc-proof-badge ${fc.phase === "verified" ? "is-verified" : "is-active"}`;
      badge.textContent = `${phase} · ${fc.service}`;
    }
    const items = [
      ["Watchdog detection", dur(t.detectionMs), "fault sent → watchdog", ""],
      ["Restart ready", dur(t.restartReadyMs), "process restart → supervisor readiness", ""],
      ["Journal replay", dur(t.replayMs), rep ? `${rep.entries} entries · hash verified` : "no verified replay in this process", ""],
      ["Complete recovery", dur(t.completeMs), "fault sent → verified state", "is-key"]
    ];
    box.innerHTML = items.map(([k, v, s, cls]) =>
      `<div class="rc-proof-item ${v === "-" ? "is-pending" : ""} ${cls}"><div class="k">${esc(k)}</div><div class="v">${esc(v)}</div><div class="s">${esc(s)}</div></div>`).join("");
  }

  function recoveries(d) {
    const box = $("#rc-recovery");
    if (!box) return;
    const rows = Array.isArray(d.recoveries) ? d.recoveries : [];
    let html = `<h3>Recovery verification</h3>`;
    if (!rows.length) {
      html += `<div class="rc-empty">${d.enabled === false ? "QNX resilience layer unavailable; no recovery data." : "No supervised restart has happened in this process. Recovery will appear here only after a real restart."}</div>`;
    } else {
      html += `<table><thead><tr><th>service</th><th>restarts</th><th>last</th><th>readiness</th></tr></thead><tbody>` +
        rows.map(r => `<tr><td>${esc(r.service)}</td><td>${esc(r.restarts)}</td><td>${ms(r.last_recovery_ms)}</td>
          <td>${r.verified ? '<span class="rc-verified">verified</span>' : '<span class="rc-pending">pending</span>'}
          <br><span class="rc-sub">${r.verified ? "supervisor saw state=up" : `state ${esc(r.state)}`}</span></td></tr>`).join("") +
        `</tbody></table>`;
    }
    const rep = d.engine_replay;
    html += `<div class="rc-sub" style="margin-top:9px"><b>Ledger replay:</b> ` +
      (rep ? `${esc(rep.entries)} entries | ${esc(rep.sessions)} session(s) | ${esc(rep.ms)} ms | ` +
        (rep.verified ? '<span class="rc-verified">hash chain verified</span>' : `<span class="rc-pending">${esc(rep.mismatches.length)} mismatch(es)</span>`)
        : "no journal replay has run in this engine process") + `</div>`;
    box.innerHTML = html;
  }

  function faults(d) {
    const grid = $("#rc-fault-grid");
    if (!grid) return;
    const fi = d.fault_injection || {};
    const enabled = !!fi.enabled;
    const haveToken = !!state.token;
    if (!grid.dataset.built) {
      grid.innerHTML = FAULTS.map(f => `<button type="button" class="rc-fault${f.hot ? " is-hot" : ""}" data-fault="${esc(f.svc)}">
        <b>${esc(f.name)}</b><span>${esc(f.note)}</span></button>`).join("");
      grid.dataset.built = "1";
    }
    grid.querySelectorAll("[data-fault]").forEach(b => {
      b.disabled = !enabled || !haveToken || !!state.lastFault[b.dataset.fault] && Date.now() - state.lastFault[b.dataset.fault] < 2200;
    });
    const note = $("#rc-fault-note");
    if (note) {
      if (!enabled) note.textContent = "Fault demonstration is disabled. Start the supervisor with -F and a LIFELINE_FAULT_TOKEN to arm it.";
      else if (!haveToken) note.textContent = "Enter the demo token minted for this run. It stays in this tab and is sent only to /api/qnx/fault.";
      else if (d.platform !== "QNX") note.textContent = "Armed. HOST-MOCK runs the same supervisor/health code, but its IPC timing is simulated, not QNX evidence.";
      else note.textContent = "Armed. Signals go through the supervisor; it verifies readiness before this view marks a recovery.";
    }
  }

  function updateFaultLog() {
    if (!state.pendingFault) return;
    const log = $("#rc-fault-log");
    if (!log) return;
    const fc = state.fault || {};
    if (fc.service !== state.pendingFault) return;
    if (fc.phase === "verified") {
      const rep = fc.rep ? `, replay ${ms(fc.timing.replayMs)} verified` : "";
      log.textContent = `Verified recovery: ${fc.service} ready in ${ms(fc.timing.restartReadyMs)}${rep}.`;
      log.className = "rc-fault-log is-ok";
      state.pendingFault = null;
    } else if (fc.phase === "restarting") {
      log.textContent = `${fc.service} restarted; waiting for the supervisor to verify readiness...`;
      log.className = "rc-fault-log";
    } else if (fc.phase === "detected") {
      log.textContent = `Watchdog detected ${fc.service} after ${ms(fc.timing.detectionMs)}; restart in progress...`;
      log.className = "rc-fault-log";
    }
  }

  function ensurePerfBox() {
    let box = $("#rc-perf");
    if (!box) {
      box = document.createElement("div");
      box.id = "rc-perf";
      box.className = "rc-perf";
      const host = document.querySelector(".rc-bottom") || document.querySelector("#view-resilience");
      if (host && host.parentNode) host.parentNode.insertBefore(box, host);
    }
    return box;
  }

  function perf(d) {
    const box = ensurePerfBox();
    if (!box) return;
    if (d.enabled === false) {
      box.innerHTML = `<h3>Measured performance</h3><p class="rc-sub">QNX layer unavailable; no performance measurements to show.</p>`;
      return;
    }
    const svc = d.services || {};
    const sup = svc.sup || {};
    const gov = svc.gov || {};
    const bus = svc.bus || {};
    const kids = Array.isArray(sup.children) ? sup.children : [];
    const num = v => (v === null || v === undefined || isNaN(Number(v))) ? null : Number(v);
    const rows = [];
    const add = (k, v, s) => { if (v !== null && v !== undefined) rows.push({ k, v: String(v), s: s || "" }); };
    add("supervisor uptime", sup.uptime_s != null ? `${Number(sup.uptime_s).toFixed(0)} s` : null, "process lifetime");
    if (kids.length) add("restarts", String(kids.reduce((a, c) => a + Number(c.restarts || 0), 0)), "supervised children, this run");
    const recs = kids.map(c => num(c.max_recovery_ms)).filter(x => x != null && x >= 0);
    if (recs.length) add("max restart readiness", `${Number(Math.max.apply(null, recs)).toFixed(1)} ms`, "process restart → supervisor sees ready");
    add("journal entries", bus.entries != null ? num(bus.entries) : null, "entries in the live bus journal");
    add("bus service p99", bus.service_us && bus.service_us.p99 != null ? `${Number(bus.service_us.p99).toFixed(1)} µs` : null, "IPC service time, p99");
    add("governor jitter p99", gov.jitter_us && gov.jitter_us.p99 != null ? `${Number(gov.jitter_us.p99).toFixed(1)} µs` : null, "100 Hz timer release, p99");
    add("heartbeat age", gov.heartbeat && gov.heartbeat.engine_seen && gov.heartbeat.age_ms != null ? ms(gov.heartbeat.age_ms) : null, "engine → governor heartbeat");
    if (!rows.length) {
      box.innerHTML = `<h3>Measured performance</h3><p class="rc-sub">No performance measurements are available for this payload.</p>`;
      return;
    }
    box.innerHTML = `<h3>Measured performance</h3><p class="rc-sub">Each value keeps its own unit and scope. Values are not normalized onto a shared scale.</p>` +
      `<div class="rc-perf-grid">${rows.map(r => `<div class="rc-perf-row"><span class="rc-perf-k">${esc(r.k)}</span><span class="rc-perf-v">${esc(r.v)}</span><span class="rc-perf-s">${esc(r.s)}</span></div>`).join("")}</div>`;
  }

  function applyFreshness(d) {
    const el = document.querySelector(".rc-arch-panel .rc-foot");
    if (!el) return;
    let f = null;
    if (d && d.fetched_at != null) f = d.fetched_at;
    if (d && f === null && d.timeline && d.timeline.fetched_at != null) f = d.timeline.fetched_at;
    if (f === null || isNaN(Number(f))) {
      el.textContent = "Priority values are requested SCHED_FIFO values; the UI shows whether QNX actually granted them. Last update: unknown.";
      return;
    }
    const fnum = Number(f);
    const age = Date.now() - fnum * 1000;
    const txt = age < 1000 ? "just now" : age < 60000 ? `${Math.round(age / 1000)} s ago` : new Date(fnum * 1000).toLocaleTimeString();
    const stale = age > 4000;
    el.classList.toggle("is-stale", stale);
    el.textContent = `Priority values are requested SCHED_FIFO values; the UI shows whether QNX actually granted them. Last update: ${txt}${stale ? " (stale)" : ""}.`;
  }

  function render(d) {
    state.data = d;
    state.fault = faultContext(d);
    applyArchitecture(d);
    proof(d);
    healthCards(d);
    metrics(d);
    perf(d);
    applyFreshness(d);
    timeline(d);
    recoveries(d);
    faults(d);
    updateFaultLog();

    if (!d.enabled) {
      setBanner("is-down", "unavailable", `<b>The QNX resilience layer is not connected.</b> ${esc(d.reason || "LIFELINE_QNX is not set.")} This view does not claim any recovery.`);
    } else if (d.platform === "QNX") {
      const sup = (d.services || {}).sup || {};
      const down = (sup.children || []).filter(c => c.state !== "up").map(c => c.name);
      setBanner(down.length ? "is-warn" : "is-ok", "QNX",
        `<b>QNX real-time layer connected.</b> Supervisor ${sup.up === false ? "unreachable" : "up"}, faults ${sup.faults_enabled ? "armed with token" : "disabled"}. ` +
        (down.length ? `Recovering/not up: ${esc(down.join(", "))}.` : "All supervised children report up."));
    } else {
      setBanner("is-host", "host-mock", `<b>Host test double: ${esc(d.platform)}.</b> Supervisor, IPC readiness and timeout behaviour are simulated. Use genuine QNX evidence for claims about QNX.`);
    }

    const sup = (d.services || {}).sup || {};
    const kids = Array.isArray(sup.children) ? sup.children : [];
    const recent = (Array.isArray(d.recoveries) ? d.recoveries : []).filter(r => r.verified);
    const down = kids.filter(c => c.state !== "up");
    const fc = state.fault || {};
    if (!d.enabled) {
      setCross("is-warn", "QNX resilience layer unavailable; recovery is not being claimed.");
    } else if (fc.focusService && fc.phase !== "verified") {
      setCross("is-warn", `${esc(fc.service)} recovery in progress; no verified recovery claimed yet.`);
    } else if (down.length) {
      setCross("is-warn", `Supervised service${down.length > 1 ? "s" : ""} ${esc(down.map(c => c.name).join(", "))} not up; recovery in progress.`);
    } else if (recent.length) {
      const r = recent[0];
      setCross(d.platform === "QNX" ? "is-ok" : "is-warn",
        `Last verified recovery${d.platform === "QNX" ? "" : " (host test double)"}: ${esc(r.service)} ready in ${ms(r.last_recovery_ms)}.`);
    } else if (kids.length) {
      setCross("is-ok", `All supervised services up; no restart event this run.`);
    } else {
      setCross("is-warn", "No supervisor telemetry yet.");
    }
  }

  async function getJSON(url, opts = {}, timeout = 6000) {
    const ac = new AbortController();
    const t = setTimeout(() => ac.abort(), timeout);
    try {
      const r = await fetch(url, { cache: "no-store", ...opts, signal: ac.signal });
      let body = null;
      try { body = await r.json(); } catch (e) { body = { error: "invalid response" }; }
      return { status: r.status, body };
    } finally { clearTimeout(t); }
  }

  async function refresh() {
    if (state.busy || document.hidden) return;
    state.busy = true;
    try {
      const { status, body } = await getJSON("/api/resilience");
      if (status === 200 && body && body.enabled !== undefined) render(body);
      else setBanner("is-down", "error", `<b>Resilience endpoint error.</b> HTTP ${esc(status)} | ${esc(body && body.error || "unknown")}`);
    } catch (e) {
      if (state.pendingFault) {
        setBanner("is-warn", "recovering", `<b>${esc(state.pendingFault)} recovery in progress.</b> The endpoint is briefly unavailable while the supervised process restarts. No verified recovery is claimed yet.`);
      } else {
        setBanner("is-down", "offline", `<b>Cannot reach the resilience endpoint.</b> ${esc(e && e.message || e)}. No recovery state is being displayed.`);
      }
    } finally { state.busy = false; }
  }

  async function inject(svc) {
    if (!state.token) { const t = $("#rc-token"); if (t) t.focus(); return; }
    const log = $("#rc-fault-log");
    const setLog = (msg, cls) => { if (log) { log.textContent = msg; log.className = `rc-fault-log ${cls || ""}`; } };
    setLog(`Requesting ${svc} through the supervisor...`);
    const grid = $("#rc-fault-grid");
    if (grid) grid.querySelectorAll("button").forEach(b => b.disabled = true);
    state.lastFault[svc] = Date.now();
    try {
      const { status, body } = await getJSON("/api/qnx/fault", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Fault-Token": state.token },
        body: JSON.stringify({ service: svc })
      });
      if (status === 200 && body && body.ok) {
        state.pendingFault = svc.replace(/_hang$/, "");
        setLog(`Supervisor accepted ${svc}. Waiting for measured recovery...`, "is-ok");
        if (state.data) applyArchitecture(state.data);
      } else {
        state.pendingFault = null;
        setLog(`Rejected (${status}): ${body && (body.error || body.detail) || "unknown error"}`, "is-error");
      }
    } catch (e) {
      if (svc === "engine" || svc === "engine_hang") {
        state.pendingFault = svc.replace(/_hang$/, "");
        setLog(`Fault sent to ${svc}. The engine is restarting; waiting for the supervisor's timeline...`, "is-ok");
        if (state.data) applyArchitecture(state.data);
      } else {
        state.pendingFault = null;
        setLog(`Request failed: ${e && e.message || e}`, "is-error");
      }
    }
    setTimeout(refresh, 500);
    setTimeout(() => { faults(state.data || {}); }, 2300);
  }

  function bind() {
    decorateArch();
    const input = $("#rc-token");
    if (input) {
      input.value = state.token;
      input.addEventListener("keydown", e => { if (e.key === "Enter") $("#rc-token-save").click(); });
    }
    const save = $("#rc-token-save");
    if (save) save.addEventListener("click", () => {
      const v = ($("#rc-token") && $("#rc-token").value || "").trim();
      state.token = v;
      try { if (v) sessionStorage.setItem(TOKEN_KEY, v); else sessionStorage.removeItem(TOKEN_KEY); } catch (e) { }
      const log = $("#rc-fault-log");
      if (log) { log.textContent = v ? "Token stored for this tab. Fault controls re-armed." : "Token cleared."; log.className = "rc-fault-log"; }
      faults(state.data || {});
    });
    const grid = $("#rc-fault-grid");
    if (grid) grid.addEventListener("click", e => {
      const b = e.target.closest("[data-fault]");
      if (b && !b.disabled) inject(b.dataset.fault);
    });
    const ref = $("#rc-refresh");
    if (ref) ref.addEventListener("click", refresh);
    document.addEventListener("click", e => {
      const b = e.target.closest("[data-goto]");
      if (b && window.LIFELINE_TEST && window.LIFELINE_TEST.setView) window.LIFELINE_TEST.setView(b.dataset.goto);
    });
    document.addEventListener("click", e => {
      const n = e.target.closest("[data-node]");
      if (n && n.dataset.node) { selectArchNode(n.dataset.node); return; }
    });
    document.addEventListener("visibilitychange", () => { if (!document.hidden) refresh(); });
  }

  window.addEventListener("load", () => {
    bind();
    refresh();
    state.timer = setInterval(refresh, 2000);
  });
})();

