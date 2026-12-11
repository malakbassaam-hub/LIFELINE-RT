"use strict";
const $ = (s, r = document) => r.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
let SID; try { SID = new URLSearchParams(location.search).get("session") || localStorage.getItem("lifeline-session"); if (!SID) { SID = Math.random().toString(36).slice(2) + Date.now().toString(36); localStorage.setItem("lifeline-session", SID); } } catch (e) { SID = "s" + Date.now(); }
let S = null, seen = new Set();
const ui = { view: "overview", intelFilter: "all", tab: "plan", sel: null, focus: null, ack: false, note: "", open: new Set(), busy: false, speed: 1, lite: false, fresh: [], animUntil: 0, mode: "play", pt: 0, playing: false, hist: null, t: null, animSig: "", briefAll: false, auto: false, stop: false };
const sleep = ms => new Promise(r => setTimeout(r, ms));
const ST = {
  unchanged: { i: "✓", t: "Still valid", c: "ok" }, still_valid: { i: "✓", t: "Re-checked, still valid", c: "ok" },
  invalid: { i: "✕", t: "Invalid", c: "bad" }, blocked_unverified: { i: "⏸", t: "Blocked until verified", c: "warn" },
  retime: { i: "⟲", t: "Valid, timing shifts", c: "info" }, stale_risk: { i: "◷", t: "Evidence stale", c: "warn" }, none: { i: "✓", t: "Valid", c: "ok" } };
const SRC = { official: "Official", field_team: "Field team", facility: "Facility", operator: "Operator", citizen: "Citizen", unverified: "Unverified" };
const PLAN = { NO_PLAN: ["No plan yet", "info"], VALIDATED: ["Plan validated, awaiting approval", "ok"], APPROVED: ["Plan approved", "ok"], NEEDS_REPLAN: ["Plan needs re-planning", "bad"], REJECTED_BY_CRITIC: ["Rejected by critic", "bad"] };
const T = m => "T+" + m;

async function api(path, body, quiet) {
  if (ui.busy && !quiet) return; if (!quiet) ui.busy = true;
  try {
    const r = await fetch(path, { method: body === undefined ? "GET" : "POST", headers: { "X-Session": SID, "Content-Type": "application/json" }, body: body === undefined ? undefined : JSON.stringify(body) });
    const j = await r.json();
    if (!r.ok) { toast(j.error || "Request failed"); return null; }
    return j;
  } catch (e) { toast("Cannot reach the server. Is it running?"); return null; } finally { if (!quiet) ui.busy = false; }
}
function toast(m) { const t = $("#toast"); t.textContent = m; t.hidden = false; clearTimeout(toast.h); toast.h = setTimeout(() => t.hidden = true, 4000); }
async function act(path, body) { const j = await api(path, body || {}); if (j) { S = j; render(); } return j; }

/* ---------------- helpers ---------------- */
const node = id => S.geo.nodes.find(n => n.id === id);
const nm = id => (node(id) || {}).name || id;
const tn = id => (S.teams.find(t => t.id === id) || {}).name || id;
const dst = d => (d.impact ? d.impact.status : "none");
const chip = (cls, txt, extra = "") => `<span class="chip ${cls}" ${extra}>${txt}</span>`;
const stChip = k => { const s = ST[k] || ST.none; return chip(s.c, `${s.i} ${s.t}`); };
const evChips = ids => (ids || []).slice(0, 6).map(i => `<button class="chip" data-ev="${i}" title="Show evidence ${i}">${i}</button>`).join(" ");
const label = (subject, attr, val) => { const [k, id] = subject.split(":"); const n = k === "road" ? `Road ${id}` : k === "team" ? `Team ${tn(id)}` : nm(id); return `${n} ${attr.replaceAll("_", " ")} ${val === true ? "available" : val === false ? "unavailable" : val}`; };

const view = () => ui.hist ? { roads: ui.hist.roads, zones: ui.hist.zones, shelters: ui.hist.shelters, teams: ui.hist.teams, decisions: ui.hist.decisions }
  : { roads: S.geo.roads, zones: S.zones, shelters: S.shelters, teams: S.teams, decisions: S.plan.decisions };
/* ---------------- render ---------------- */
const VIEWS = new Set(["overview", "map", "intel", "network", "plans", "agents", "audit", "resilience"]);
const VIEW_FOR_STEP = { 1: "plans", 2: "map", 3: "network", 4: "plans", 5: "plans" };
function setView(v) {
  if (!VIEWS.has(v)) return;
  ui.view = v; applyView(); window.scrollTo({ top: 0 });
}
function applyView() {
  const v = ui.view;
  document.querySelectorAll(".view").forEach(el => el.hidden = el.dataset.view !== v);
  document.querySelectorAll("#mainnav [data-view]").forEach(b => {
    const on = b.dataset.view === v;
    if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current");
  });
  const vs = $("#viewselect"); if (vs && vs.value !== v) vs.value = v;
  const mw = $("#mapwrap");
  const slot = v === "map" ? $("#live-map-slot") : v === "audit" ? $("#audit-map-slot") : $("#overview-map-slot");
  if (mw && slot && mw.parentElement !== slot) slot.appendChild(mw);
  if (mw) { mw.classList.toggle("preview", v === "overview"); mw.classList.toggle("auditmap", v === "audit"); }
  const tl = $("#timeline");
  const tslot = v === "audit" ? $("#audit-timeline-slot") : $("#map-timeline-slot");
  if (tl && tslot && tl.parentElement !== tslot) tslot.appendChild(tl);
  const ctx = $("#ctx");
  if (ctx && mw) {
    if (["overview", "map", "audit"].includes(v)) { if (ctx.parentElement !== mw) mw.appendChild(ctx); ctx.classList.remove("ctx-global"); }
    else { if (ctx.parentElement !== document.body) document.body.appendChild(ctx); ctx.classList.add("ctx-global"); }
  }
}
function render() {
  if (!S) return;
  renderTop(); renderStepper(); renderOverview(); renderFeed(); bindFeed(); renderIntel(); renderControls(); renderKpis(); renderImpact(); renderBrief(); renderMap(); renderMapStatus(); renderTimeline(); renderTabs(); renderApprove(); renderNetwork(); renderAgents(); renderAudit(); applyView();
}
function renderTop() {
  const m = S.meta, p = PLAN[S.plan.status] || PLAN.NO_PLAN, ex = m.extractor;
  $("#scen").innerHTML = `<b>${esc(m.name)}</b><span>${esc(m.city)}</span>`;
  $("#pills").innerHTML = `<span class="pill info" title="Scenario clock">◷ ${T(m.now)}</span>
    <span class="pill ${p[1]}">${p[1] === "ok" ? "●" : p[1] === "bad" ? "▲" : "○"} ${p[0]}</span>
    <span class="pill ${ex.live && ex.state === "ok" ? "ok" : "warn"}" title="${esc(ex.label)}">${ex.live ? "◆" : "○"} ${esc(ex.status)}</span>`;
}
async function runNext(goToView) {
  const nx = S && S.meta.next; if (!nx) return;
  const id = nx.id, j = await act("/api/step"); if (!j) return;
  ui.tab = { 1: "plan", 2: "deps", 3: "verify", 4: "plan", 5: "compare" }[id] || ui.tab;
  if (goToView) ui.view = VIEW_FOR_STEP[id] || ui.view;
  render();
}
function renderStepper() {
  const m = S.meta, nx = m.next;
  $("#stepper").innerHTML = `<ol class="steps" aria-label="Guided scenario">${m.phases.map(p => `<li class="${p.done ? "done" : nx && nx.id === p.id ? "next" : ""}"><span class="dot">${p.done ? "✓" : p.id}</span><span>${esc(p.title)}</span></li>`).join("")}</ol>
    <div class="scenario-actions"><button class="btn primary" id="go" ${nx ? "" : "disabled"}>${nx ? `Run step ${nx.id}` : "Scenario complete"}</button><button class="btn" id="auto">${ui.auto ? "■ Stop" : "▶ Autoplay"}</button><button class="btn ghost" id="reset" title="Reset the scenario">Reset</button></div>`;
  $("#go").onclick = () => runNext(ui.view === "overview");
  $("#auto").onclick = () => ui.auto ? (ui.stop = true) : autoplay();
  $("#reset").onclick = async () => { ui.sel = ui.focus = ui.hist = null; ui.pt = 0; ui.playing = false; seen = new Set(); ui.tab = "plan"; ui.view = "overview"; await act("/api/reset"); };
}
function renderOverview() {
  const m = S.meta, p = PLAN[S.plan.status] || PLAN.NO_PLAN, nx = m.next;
  const im = S.impact, affected = im && im.needs_replan ? (im.counts.invalid || 0) + (im.counts.blocked_unverified || 0) : 0;
  $("#ov-sub").textContent = `${m.city.replace(" (fictional city)", "")} · scenario clock ${T(m.now)} · ${nx ? "next: " + nx.title : "scenario complete"}`;
  $("#ov-map-status").textContent = S.plan.decisions.length ? `${S.plan.decisions.length} decisions · ${S.zones.filter(z => z.unserved).length} zones uncovered · ${S.geo.roads.filter(r => stateOf(r) !== "open").length} roads interrupted` : "No plan yet. The first reports reveal the city's needs.";
  const el = $("#ov-summary");
  el.innerHTML = `<div class="panel-head"><div><h2>Command status</h2><p class="tiny">Live engine state, not a mock dashboard.</p></div>${chip(p[1], p[0])}</div>
    <div class="status-list">
      <div><span>Decision state</span><b>${S.approval && S.approval.state === "approved" ? "Approved by a person" : "Human approval pending"}</b></div>
      <div><span>Affected decisions</span><b class="${affected ? "danger-text" : ""}">${affected || "None"}</b></div>
      <div><span>Evidence items</span><b>${S.stats.evidence}</b><small>${S.stats.disputed} disputed</small></div>
      <div><span>Teams available</span><b>${S.stats.teams_ok}/${S.stats.teams}</b><small>${S.stats.free} free shelter places</small></div>
      <div><span>Next action</span><b>${nx ? esc(nx.title) : "Review and approve"}</b></div>
    </div>`;
  const btn = $("#ov-next"); btn.textContent = nx ? `Run step ${nx.id}` : "Open plans"; btn.disabled = false;
  btn.onclick = () => nx ? runNext(true) : setView("plans");
}
function renderMapStatus() {
  const el = $("#map-status-panel"); if (!el) return;
  const M = view(), unsafe = S.impact && S.impact.needs_replan;
  const interrupted = M.roads.filter(r => stateOf(r) !== "open").length;
  const uncovered = M.zones.filter(z => z.unserved).length;
  const sel = ui.sel ? `<div class="focusline">${chip("info", "Focus active")} <span>${esc(ui.sel.t)} ${esc(ui.sel.id)} selected</span></div>` : "";
  el.innerHTML = `<div class="panel-head"><h2>Map status</h2>${chip(unsafe ? "bad" : "ok", unsafe ? "▲ Plan affected" : "● Current")}</div>
    <div class="mini-stats"><div><b>${interrupted}</b><span>roads interrupted</span></div><div><b>${uncovered}</b><span>zones uncovered</span></div><div><b>${S.stats.teams_ok}/${S.stats.teams}</b><span>teams ready</span></div></div>${sel}
    <p class="tiny">The map is engine state. Select a team, road, zone or shelter to trace what it touches.</p>`;
}
const INTEL_FILTERS = [["all", "All reports"], ["field", "Field sources"], ["official", "Official sources"], ["issues", "Needs attention"]];
function intelMatch(r) {
  const f = ui.intelFilter;
  if (f === "field") return ["field_team", "citizen"].includes(r.source_class);
  if (f === "official") return ["official", "facility", "operator"].includes(r.source_class);
  if (f === "issues") return r.status !== "extracted";
  return true;
}
function renderFeed() {
  const visible = S.reports.filter(intelMatch);
  const rows = visible.map(r => {
    const fresh = !seen.has(r.id); seen.add(r.id);
    const sc = { extracted: ["ok", "Evidence extracted"], duplicate: ["info", "Duplicate, counted once"], echo: ["info", "Copied text, not independent"], quarantined: ["bad", "Quarantined"], extraction_failed: ["bad", "Extraction failed"], no_claims: ["warn", "No usable claims"] }[r.status] || ["info", r.status];
    if (fresh) ui.fresh.push(r.id);
    return `<article class="rep ${r.status === "quarantined" ? "q" : ""} ${fresh ? "fresh" : ""}" data-ent="rep:${r.id}" data-rep="${r.id}" tabindex="0"><div class="h"><b>${esc(r.id)}</b> ${esc(SRC[r.source_class] || r.source_class)} · ${esc(r.source_id)} · ${T(r.received_at)} ${chip(sc[0], sc[1])}</div>
      <p>${esc(r.text)}</p>${r.note ? `<div class="n">${esc(r.note)}</div>` : ""}
      <div class="claims">${r.claims.map(c => `<button class="chip" data-ev="${c.evidence_id}" title="Open evidence ${c.evidence_id}">${esc(label(c.subject, c.attr, c.value))}</button>`).join("")}</div>
      ${r.extractor ? `<div class="n" style="color:var(--mute)">Extractor: ${esc(r.extractor)}</div>` : ""}</article>`;
  }).join("");
  $("#feed").innerHTML = rows || `<p class="sub">${S.reports.length ? "No reports match this filter." : "No reports yet. Run step 1 or add a report."}</p>`;
}
function renderIntel() {
  const total = S.reports.length, issues = S.reports.filter(r => r.status !== "extracted").length;
  const count = id => id === "all" ? total : S.reports.filter(r => { const old = ui.intelFilter; ui.intelFilter = id; const hit = intelMatch(r); ui.intelFilter = old; return hit; }).length;
  $("#intel-filters").innerHTML = INTEL_FILTERS.map(([k, l]) => `<button class="${ui.intelFilter === k ? "on" : ""}" data-filter="${k}" aria-pressed="${ui.intelFilter === k}">${l} <span>${count(k)}</span></button>`).join("");
  $("#intel-filters").querySelectorAll("[data-filter]").forEach(b => b.onclick = () => { ui.intelFilter = b.dataset.filter; renderFeed(); bindFeed(); renderIntel(); });
  $("#intel-count").textContent = `${S.reports.filter(intelMatch).length} of ${total} reports match`;
  $("#intel-summary").innerHTML = `<div class="panel-head"><h2>Evidence quality</h2>${chip(issues ? "warn" : "ok", issues ? `${issues} need attention` : "All reports usable")}</div>
    <div class="status-list"><div><span>Evidence items</span><b>${S.stats.evidence}</b></div><div><span>Disputed</span><b>${S.stats.disputed}</b></div><div><span>Reports received</span><b>${total}</b></div><div><span>Sources</span><b>${new Set(S.reports.map(r => r.source_class)).size || 0}</b></div></div>
    <p class="tiny">Duplicates and copied text are counted once. Quarantined reports never become evidence.</p>`;
  const q = S.verify_queue.slice(0, 3);
  $("#intel-verify").innerHTML = `<div class="panel-head"><div><h2>Verify next</h2><p class="tiny">Ordered by people unlocked.</p></div>${chip(q.length ? "warn" : "ok", q.length ? `${S.verify_queue.length} open` : "Clear")}</div>
    ${q.length ? q.map(x => `<div class="verify-item"><b>${esc(x.label)}</b><span>${esc(x.ask)}</span>${x.kind === "disputed" ? `<small>${x.unlock_people >= 0 ? "+" + x.unlock_people : x.unlock_people} people if confirmed</small>` : ""}</div>`).join("") : `<p class="sub">Nothing needs verification right now.</p>`}`;
  const c = $("#intel-controls"); if (c) c.onclick = () => { const d = $("#controls"); if (d) d.open = true; setView("map"); setTimeout(() => { const r = $("#rt"); if (r) r.focus(); }, 80); };
}
function bindFeed() { $("#feed").querySelectorAll("[data-rep]").forEach(a => a.onclick = e => { if (e.target.closest("[data-ev]")) return; setFocus("rep", a.dataset.rep); }); }
function renderControls() {
  const d = $("#controls"); if (d.dataset.built) return; d.dataset.built = 1;
  const opt = (arr, f) => arr.map(f).join("");
  $("#ctlbody").innerHTML = `
  <label for="rt">Add a report (any text; the collector extracts claims)</label><textarea id="rt" rows="3" placeholder="Example: Lowfield: 20 people trapped, 3 children. Water rising."></textarea>
  <div class="row"><select id="rc" aria-label="Source class">${["citizen", "field_team", "official", "facility", "unverified"].map(c => `<option value="${c}">${SRC[c]}</option>`).join("")}</select><input id="rs" value="console" aria-label="Source id"></div>
  <div class="row"><button class="btn" id="addrep">Add report</button></div><hr>
  <label for="roadsel">Change a road</label><div class="row"><select id="roadsel">${opt(S.geo.roads, r => `<option value="${r.id}">${r.id} ${esc(r.name)}</option>`)}</select><button class="btn danger" data-road="closed">Close</button><button class="btn" data-road="open">Open</button></div>
  <div class="row"><button class="btn" id="conf" style="flex:1">Inject conflicting reports for this road</button></div><hr>
  <label for="shsel">Shelter free places</label><div class="row"><select id="shsel">${opt(S.shelters, s => `<option value="${s.id}">${esc(s.name)}</option>`)}</select><input id="shn" type="number" min="0" max="500" value="10"><button class="btn" id="shgo">Set</button></div><hr>
  <label for="tmsel">Team status</label><div class="row"><select id="tmsel">${opt(S.teams, t => `<option value="${t.id}">${esc(t.name)}</option>`)}</select><button class="btn danger" data-team="0">Down</button><button class="btn" data-team="1">Back</button></div><hr>
  <label>Time and planning</label><div class="row"><button class="btn" data-adv="30">Advance 30 min</button><button class="btn" id="mkplan">Build plan now</button><button class="btn" id="rp">Re-plan</button></div>`;
  const c = (kind, p) => act("/api/control", { kind, ...p });
  $("#addrep").onclick = () => { const t = $("#rt").value.trim(); if (!t) return toast("Type a report first."); c("report", { text: t, source_class: $("#rc").value, source_id: $("#rs").value || "console" }).then(() => $("#rt").value = ""); };
  d.querySelectorAll("[data-road]").forEach(b => b.onclick = () => c("road", { road: $("#roadsel").value, status: b.dataset.road }));
  $("#conf").onclick = () => c("conflict", { road: $("#roadsel").value });
  $("#shgo").onclick = () => c("shelter", { shelter: $("#shsel").value, free: +$("#shn").value });
  d.querySelectorAll("[data-team]").forEach(b => b.onclick = () => c("team", { team: $("#tmsel").value, available: b.dataset.team === "1" }));
  d.querySelectorAll("[data-adv]").forEach(b => b.onclick = () => act("/api/advance", { minutes: +b.dataset.adv }));
  $("#mkplan").onclick = () => act("/api/plan"); $("#rp").onclick = () => act("/api/replan");
}
function renderKpis() {
  const s = S.stats, p = PLAN[S.plan.status] || PLAN.NO_PLAN;
  const served = S.plan.decisions.reduce((a, d) => a + d.people, 0), need = S.zones.reduce((a, z) => a + (z.people || 0), 0);
  $("#kpis").innerHTML = [[s.reports, "Reports received"], [s.disputed, "Disputed items"], [s.free, "Free shelter places"], [`${s.teams_ok}/${s.teams}`, "Teams available"], [`${served}/${need}`, "People planned / reported"], [S.plan.version ? "P" + S.plan.version : "-", "Plan version"]]
    .map(([v, l]) => `<div class="kpi"><b>${v}</b><span>${l}</span></div>`).join("");
}
function renderImpact() {
  const im = S.impact, el = $("#impact"), st = S.plan.status;
  const plural = (n, one, many) => `${n} ${n === 1 ? one : (many || one + "s")}`;
  const joinAnd = a => a.length < 2 ? (a[0] || "") : a.slice(0, -1).join(", ") + (a.length > 2 ? "," : "") + " and " + a[a.length - 1];
  if (!S.plan.decisions.length && !S.plan.unserved.length) { el.innerHTML = `<div class="impact info"><p>No plan yet. Run step 1 to collect the first reports and build an initial plan.</p>${S.meta.next ? `<button class="btn primary" id="impactgo">Run step 1</button>` : ""}</div>`; const b = $("#impactgo"); if (b) b.onclick = () => runNext(true); return; }
  if (im && im.needs_replan) {
    const c = im.counts, bad = (c.invalid || 0) + (c.blocked_unverified || 0), tot = S.plan.decisions.length;
    const retime = c.retime || 0, stale = c.stale_risk || 0, still = c.still_valid || 0, unchanged = c.unchanged || 0;
    const bits = [`${bad} of ${tot} decisions ${bad === 1 ? "is" : "are"} affected (${im.people_at_risk} people)`];
    if (retime) bits.push(`${plural(retime, "decision")} will shift in time`);
    if (stale) bits.push(`${plural(stale, "decision")} rely on stale evidence`);
    if (still) bits.push(`${plural(still, "decision")} ${still === 1 ? "was" : "were"} re-checked and remain valid`);
    bits.push(`${unchanged} ${unchanged === 1 ? "is" : "are"} untouched`);
    el.innerHTML = `<div class="impact bad"><p><b>▲ Plan ${S.plan.id} is no longer safe to approve.</b> ${joinAnd(bits)}. ${im.uncovered.length ? `${plural(im.uncovered.length, "zone")} ${im.uncovered.length === 1 ? "has" : "have"} uncovered demand.` : ""}</p>
      <button class="btn" id="seeimp">See what changed</button><button class="btn primary" id="doreplan">${S.draft ? "Accept draft re-plan" : "Re-plan affected decisions"}</button>
      ${S.draft ? `<div class="draftline">◆ <b>Draft prepared automatically</b>, critic ${S.draft.review_passed ? "✓ passed" : "✕ rejected"}: keeps ${S.draft.kept}, replaces ${S.draft.removed}, adds ${S.draft.added}${S.draft.preempted ? `, reschedules ${plural(S.draft.preempted, "lower-priority mission")}` : ""}. Violet dotted routes on the map preview it. Nothing changes until a person accepts.</div>` : ""}</div>`;
    $("#seeimp").onclick = () => { ui.tab = "deps"; renderTabs(); setView("network"); }; $("#doreplan").onclick = () => act("/api/replan").then(() => { ui.tab = "compare"; setView("plans"); render(); });
  } else if (S.diff && st !== "NO_PLAN") {
    const d = S.diff;
    el.innerHTML = `<div class="impact ok"><p><b>✓ Plan ${S.plan.id} replaces ${"P" + d.old_version}.</b> ${d.kept.length} decisions kept, ${d.removed.length} removed, ${d.added.length} added. Every untouched decision was preserved (${d.unchanged_preserved}/${d.unchanged_total}).</p><button class="btn" id="seecmp">Compare plans</button></div>`;
    $("#seecmp").onclick = () => { ui.tab = "compare"; setView("plans"); renderTabs(); };
  } else el.innerHTML = `<div class="impact ok"><p><b>✓ All ${S.plan.decisions.length} decisions rely on current evidence.</b> ${S.plan.unserved.length ? `${plural(S.plan.unserved.length, "case")} cannot be served yet (see Plan).` : ""}</p></div>`;
}

/* ---------------- tabs ---------------- */
const TABS = [["plan", "Plan"], ["deps", "Dependencies"], ["compare", "Compare"], ["verify", "Verify"]];
function renderTabs() {
  $("#tabs").innerHTML = TABS.map(([k, l]) => `<button role="tab" aria-selected="${ui.tab === k}" data-tab="${k}">${l}${k === "verify" && S.verify_queue.length ? ` (${S.verify_queue.length})` : ""}</button>`).join("");
  $("#tabs").querySelectorAll("button").forEach(b => b.onclick = () => { ui.tab = b.dataset.tab; renderTabs(); });
  const body = $("#tabbody");
  if (ui.lastTab !== ui.tab) { body.scrollTop = 0; ui.lastTab = ui.tab; }
  const fn = { plan: tabPlan, deps: tabNet, compare: tabCompare, verify: tabVerify }[ui.tab] || tabPlan;
  body.innerHTML = fn();
  body.querySelectorAll("[data-sel]").forEach(el => el.onclick = e => { if (e.target.closest("[data-ev]")) return; const id = el.dataset.sel; ui.open.has(id) ? ui.open.delete(id) : ui.open.add(id); setFocus("dec", id); renderTabs(); });
  body.querySelectorAll("[data-agent]").forEach(b => b.onclick = () => setFocus("agent", b.dataset.agent));
  body.querySelectorAll(".nn").forEach(n => n.onclick = () => { const [t, id] = n.dataset.ent.split(/:(.+)/); if (["road", "zone", "shelter", "team", "dec", "rep"].includes(t)) setFocus(t, id); });
  const ne = $("#netexp"); if (ne) ne.onclick = openNet;
  applyFocus();
  const v = $("#verifyledger"); if (v) v.onclick = async () => { const j = await api("/api/state"); if (j) { S = j; render(); toast(S.ledger.ok ? "Ledger chain verified: no entry was altered." : "Ledger chain is BROKEN at entry " + S.ledger.broken_at); } };
}
function missionCard(d) {
  const s = dst(d), m = ST[s] || ST.none, open = ui.open.has(d.id), im = d.impact;
  return `<article class="mis ${m.c}" data-sel="${d.id}" data-ent="dec:${d.id}" tabindex="0">
    <div class="h"><span>${d.id} · ${esc(tn(d.team))} → ${esc(nm(d.zone))} → ${esc(nm(d.shelter))}</span><span>${d.people} people</span></div>
    <div class="m">Starts ${T(d.start)}, pickup ${T(d.eta_pickup)}, shelter ${T(d.eta_dropoff)} · ${chip(d.tier === 1 ? "bad" : d.tier === 2 ? "warn" : "info", "P" + d.tier)} ${stChip(s)}</div>
    ${im && im.reasons.length ? `<ul>${im.reasons.map(r => `<li class="why">${esc(r.text)} ${evChips(r.evidence_ids)}</li>`).join("")}</ul>` : ""}
    ${open ? `<ul><li>${esc(d.rationale)}</li><li>Route: ${d.route.map(x => esc(nm(x))).join(" → ")}</li><li>Evidence: ${evChips([...new Set(d.deps.flatMap(x => x.evidence_ids))])}</li>
      <li><b>Valid only while:</b><ul>${d.tripwires.map(t => `<li>${esc(t)}</li>`).join("")}</ul></li>${d.warnings.map(w => `<li style="color:#ffc866">⚠ ${esc(w)}</li>`).join("")}</ul>` : `<div class="m">Click for evidence and break conditions</div>`}</article>`;
}
function tabPlan() {
  const p = S.plan; if (!p.decisions.length && !p.unserved.length) return `<p class="sub">No plan yet. Run step 1 in the guided scenario, or add reports and choose Build plan now.</p>`;
  const un = p.unserved.map(u => `<article class="mis ${u.code === "NEEDS_INFO" || u.code === "NEEDS_VERIFICATION" ? "warn" : "bad"}"><div class="h"><span>${esc(nm(u.zone))} not served</span><span>${u.people ? u.people + " people" : ""}</span></div><div class="m">${chip("warn", u.code.replaceAll("_", " ").toLowerCase())} ${esc(u.reason)} ${evChips(u.evidence_ids)}</div></article>`).join("");
  const list = [...p.decisions].sort((a, b) => a.rank - b.rank || a.start - b.start).map(missionCard).join("");
  return `<p class="sub">Plan ${p.id}. Times are minutes after dispatch. Each mission lists the evidence it relies on and the conditions that would break it.</p>${un}${list}`;
}
function tabCompare() {
  const d = S.diff; if (!d) return `<p class="sub">Comparison appears after a re-plan. Run step 4, or re-plan from the banner.</p>`;
  const sh = Object.keys({ ...d.shelter_before, ...d.shelter_after }).sort();
  return `<div class="tiles"><div class="tile"><b>${d.kept.length}</b><span>kept</span></div><div class="tile"><b>${d.removed.length}</b><span>removed</span></div><div class="tile"><b>${d.added.length}</b><span>added</span></div><div class="tile"><b>${d.served_before}→${d.served_after}</b><span>people planned</span></div></div>
  <p class="sub">${d.unchanged_preserved} of ${d.unchanged_total} untouched decisions were preserved. Only decisions broken by evidence were replaced${d.preempted ? `, plus ${d.preempted} lower-priority mission(s) rescheduled behind a higher-priority case` : ""}.</p>
  <h2>Removed</h2>${d.removed.map(r => `<div class="tr"><div class="h"><b>${r.id}</b> ${esc(tn(r.team))} → ${esc(nm(r.zone))} → ${esc(nm(r.shelter))} · ${r.people} ${r.preempted ? chip("info", "↧ rescheduled for higher priority") : stChip(r.status)}</div>${r.reasons.map(x => `<div class="mute">${esc(x.text)} ${evChips(x.evidence_ids)}</div>`).join("")}</div>`).join("") || `<p class="sub">None.</p>`}
  <h2 style="margin-top:10px">Kept</h2>${d.kept.map(k => `<div class="tr"><div class="h"><b>${k.id}</b> ${k.rerouted ? chip("info", "⟲ rerouted") : k.retimed ? chip("info", `⟲ shifts ${k.shift > 0 ? "+" : ""}${k.shift} min`) : chip("ok", "✓ unchanged")}</div></div>`).join("")}
  <h2 style="margin-top:10px">Added</h2>${d.added.map(a => `<div class="tr"><div class="h"><b>${a.id}</b> ${esc(tn(a.team))} → ${esc(nm(a.zone))} → ${esc(nm(a.shelter))} · ${a.people} ${a.replaces.length ? chip("info", "replaces " + a.replaces.join(", ")) : chip("info", "new demand")}</div></div>`).join("") || `<p class="sub">None.</p>`}
  <h2 style="margin-top:10px">Shelter load, before and after</h2>${sh.map(s => { const f = (S.shelters.find(x => x.id === s) || {}).free || 1; return `<div class="tr"><div class="h">${esc(nm(s))}: ${d.shelter_before[s] || 0} → ${d.shelter_after[s] || 0} of ${f} free</div><div class="bar" title="before"><i style="width:${Math.min(100, 100 * (d.shelter_before[s] || 0) / f)}%"></i></div><div class="bar" style="margin-top:3px" title="after"><i class="b" style="width:${Math.min(100, 100 * (d.shelter_after[s] || 0) / f)}%"></i></div></div>`; }).join("")}`;
}
function tabVerify() {
  const q = S.verify_queue; if (!q.length) return `<p class="sub">Nothing needs verification right now.</p>`;
  return `<p class="sub">Ordered by how many people a confirmation would unlock, then by minutes saved. Computed by re-planning with each item assumed true.</p>${q.map(x => `<div class="tr"><div class="h">${chip(x.kind === "disputed" ? "warn" : "info", x.kind)} <b>${esc(x.label)}</b></div><div class="mute">${esc(x.note)} ${evChips(x.evidence_ids)}</div><div>${esc(x.ask)}</div>${x.kind === "disputed" ? `<div class="mute">If confirmed open: ${x.unlock_people >= 0 ? "+" + x.unlock_people : x.unlock_people} people planned, ${x.unlock_minutes} min average pickup change.</div>` : ""}</div>`).join("")}`;
}
function tabAgents() {
  return `<p class="sub">Real execution trace. Only the Collector may use a language model; every other step is deterministic code.</p>${S.trace.map(t => `<div class="tr"><div class="h"><b>${esc(t.agent)}</b> ${chip(t.status === "ok" ? "ok" : t.status === "failed" || t.status === "rejected" || t.status === "blocked" ? "bad" : "info", t.status)} <span class="mute">${esc(t.tool)} · ${t.ms} ms · ${T(t.at)}</span></div><div>${esc(t.task)}: ${esc(t.summary)}</div></div>`).join("") || `<p class="sub">No activity yet.</p>`}`;
}
function tabLedger() {
  const L = S.ledger;
  return `<div class="tr"><div class="h">${chip(L.ok ? "ok" : "bad", L.ok ? "✓ Chain intact" : "✕ Chain broken at " + L.broken_at)} <span class="mute">${L.length} entries</span> <button class="btn" id="verifyledger">Verify chain</button></div></div>${L.entries.map(e => `<div class="tr"><div class="h"><b>#${e.seq}</b> ${esc(e.kind)} <span class="mute">${esc(e.actor)} · ${T(e.at)}</span></div><div class="hash">${e.hash.slice(0, 16)}… ← ${e.prev.slice(0, 8)}…</div></div>`).join("")}`;
}
function networkChangesHtml() {
  const ch = (S.impact && S.impact.changes) || [];
  const rows = ch.map(c => `<div class="change-row"><div><b>${esc(c.label)}</b><span>${esc(c.attr.replaceAll("_", " "))}</span></div><div class="change-values"><b>${esc(String(c.before))}</b><span>→</span><b>${esc(String(c.after))}</b>${chip(c.after_status === "disputed" ? "warn" : "ok", c.after_status)}</div><div class="tiny">Affects ${c.affected.map(a => esc(a)).join(", ")} ${evChips(c.evidence_ids)}</div></div>`).join("");
  const conflicts = S.conflicts.map(c => `<div class="change-row"><div class="h">${chip("warn", "Disputed")} ${esc(label(c.subject, c.attr, ""))}</div><div class="tiny">${esc(c.note)} ${evChips(c.evidence_ids)}</div></div>`).join("");
  return `${rows || `<p class="sub">Nothing relied on by the plan has changed yet.</p>`}${conflicts ? `<h2>Disputed evidence</h2>${conflicts}` : ""}`;
}
function bindNetwork(scope) {
  scope.querySelectorAll(".nn").forEach(n => n.onclick = () => { const [t, id] = n.dataset.ent.split(/:(.+)/); if (["road", "zone", "shelter", "team", "dec", "rep"].includes(t)) setFocus(t, id); });
  scope.querySelectorAll("[data-agent]").forEach(b => b.onclick = () => setFocus("agent", b.dataset.agent));
}
function renderNetwork() {
  const tb = $("#network-toolbar"), body = $("#network-body"), ch = $("#network-changes"), chb = $("#network-changes-body");
  if (!S.plan.decisions.length) {
    tb.innerHTML = `<span class="tiny">The network appears once a plan exists.</span>`;
    body.innerHTML = `<div class="panel-empty"><b>No decision network yet.</b><span>Run step 1 to build the first plan and connect reports, evidence, decisions and resources.</span><button class="btn primary" id="network-step">Run step 1</button></div>`;
    chb.innerHTML = "";
    const b = $("#network-step"); if (b) b.onclick = () => runNext(true);
    return;
  }
  const m = netModel();
  const hot = ((S.impact && S.impact.changes) || []).length;
  tb.innerHTML = `<div class="network-meta"><span>${chip("info", `${m.decs.length} decisions`)}<span>${chip("info", `${m.keys.length} evidence keys`)}</span><span>${chip(hot ? "warn" : "ok", `${hot} changed`)}</span></div><button class="btn" id="netexpand">Expand network</button>`;
  body.innerHTML = netSvg(1080, Math.max(500, Math.max(m.decs.length, m.keys.length, m.res.length) * 34));
  chb.innerHTML = networkChangesHtml();
  ch.open = !!(S.impact && S.impact.needs_replan);
  $("#netexpand").onclick = openNet;
  bindNetwork(body);
  applyFocus();
}
function renderAgents() {
  const ex = S.meta.extractor, ok = S.trace.filter(t => t.status === "ok").length, bad = S.trace.filter(t => ["failed", "rejected", "blocked"].includes(t.status)).length;
  $("#agents-rail").innerHTML = agentRail();
  $("#agents-status").innerHTML = `<div class="panel-head"><h2>Model status</h2>${chip(ex.live ? "ok" : "warn", ex.live ? "Live Gemini" : "Rules fallback")}</div>
    <div class="status-list"><div><span>Extractor</span><b>${esc(ex.mode)}</b><small>${esc(ex.status)}</small></div><div><span>Trace events</span><b>${S.trace.length}</b><small>${ok} ok · ${bad} blocked</small></div><div><span>Language model</span><b>${ex.live ? "Collector only" : "Not configured"}</b><small>${esc(ex.label)}</small></div></div>`;
  $("#agents-body").innerHTML = `<div class="panel-head"><div><h2>Execution trace</h2><p class="tiny">Every step is real. Failures fall back visibly; nothing is invented.</p></div></div>
    ${S.trace.length ? S.trace.map(t => `<div class="trace-row"><div class="h"><b>${esc(t.agent)}</b>${chip(t.status === "ok" ? "ok" : ["failed", "rejected", "blocked"].includes(t.status) ? "bad" : "info", t.status)}<span class="mute">${esc(t.tool)} · ${t.ms} ms · ${T(t.at)}</span></div><div>${esc(t.task)}: ${esc(t.summary)}</div></div>`).join("") : `<p class="sub">No agent activity yet. Run a scenario step.</p>`}`;
  $("#agents-rail").querySelectorAll("[data-agent]").forEach(b => b.onclick = () => setFocus("agent", b.dataset.agent));
  applyFocus();
}
function renderAudit() {
  const L = S.ledger;
  $("#audit-ledger").innerHTML = `<div class="panel-head"><div><h2>Decision ledger</h2><p class="tiny">Hash-chained. Any altered entry breaks the chain.</p></div>${chip(L.ok ? "ok" : "bad", L.ok ? "Chain intact" : "Broken")}</div>${tabLedger()}`;
  const v = $("#verifyledger"); if (v) v.onclick = async () => { const j = await api("/api/state"); if (j) { S = j; render(); toast(S.ledger.ok ? "Ledger chain verified: no entry was altered." : "Ledger chain is BROKEN at entry " + S.ledger.broken_at); } };
  const live = $("#audit-live"); if (live) live.onclick = () => { ui.mode = "play"; goTo(S.timeline.now); };
  applyFocus();
}

/* ---------------- approval ---------------- */
function renderApprove() {
  const el = $("#approve"), rv = S.review, p = S.plan, a = S.approval;
  if (!rv) { el.innerHTML = `<h2>Human approval</h2><p class="sub">Approval opens once a plan exists.</p>`; return; }
  const needs = S.impact && S.impact.needs_replan, warn = rv.warnings.length;
  const can = rv.passed && !needs && (!warn || ui.ack);
  const stl = { pending: ["info", "Awaiting decision"], approved: ["ok", "Approved"], rejected: ["bad", "Rejected"], review_requested: ["warn", "Review requested"], revoked: ["bad", "Approval revoked by new evidence"], blocked: ["bad", "Blocked by critic"], none: ["info", "-"] }[a.state];
  el.innerHTML = `<h2>Human approval · Independent critic</h2>
   <div class="apstatus">${chip(stl[0], stl[1])} ${chip(rv.passed ? "ok" : "bad", rv.passed ? "✓ Critic: all checks pass" : `✕ Critic: ${rv.violations.length} violation(s)`)} ${warn ? chip("warn", `⚠ ${warn} warning(s)`) : ""}</div>
   <details class="apchecks"><summary>${rv.passed ? "✓ Critic checks" : `✕ Critic violations (${rv.violations.length})`} · show details</summary>
     <div class="checks">${rv.checks.map(c => `<span class="${c.passed ? "" : "f"}">${c.passed ? "✓" : "✕"} ${c.id} ${esc(c.label)}</span>`).join("")}</div>
     ${rv.violations.slice(0, 3).map(v => `<div class="viol">✕ ${esc(v.text)}</div>`).join("")}
   </details>
   ${warn ? `<details class="apwarn"><summary>⚠ ${warn} warning(s) — show</summary>${rv.warnings.slice(0, 12).map(w => `<div class="sub">⚠ ${esc(w.text)}</div>`).join("")}</details><label class="ack"><input type="checkbox" id="ack" ${ui.ack ? "checked" : ""}> I have read the warnings</label>` : ""}
   <textarea id="note" placeholder="Decision note (kept in the ledger)">${esc(ui.note)}</textarea>
   <div class="row aprow"><button class="btn primary" id="ap" ${can ? "" : "disabled"}>Approve plan</button><button class="btn" id="rq">Request review</button><button class="btn danger" id="rj">Reject</button></div>
   ${!can ? `<p class="sub apnote">${needs ? "Re-plan first: new evidence affects this plan." : !rv.passed ? "The critic rejected this plan." : "Acknowledge the warnings to approve."}</p>` : ""}
   <p class="sub apnote">Approving records a decision in the ledger. It does not dispatch anyone.</p>`;
  const ack = $("#ack"); if (ack) ack.onchange = () => { ui.ack = ack.checked; renderApprove(); };
  $("#note").oninput = e => ui.note = e.target.value;
  const dec = action => act("/api/decide", { action, note: ui.note, acknowledge: ui.ack }).then(j => { if (j) { ui.note = ""; ui.ack = false; if (action === "approve") { ui.mode = "play"; ui.pt = 0; ui.playing = true; ui.lastTs = 0; ui.hist = null; ui.view = "map"; $("#caption").hidden = false; $("#caption").textContent = `Plan ${S.plan.id} approved by a person. In the simulation, teams now follow the new routes.`; setTimeout(() => $("#caption").hidden = true, 4500); render(); requestAnimationFrame(tick); } else render(); } });
  $("#ap").onclick = () => dec("approve"); $("#rq").onclick = () => dec("request_review"); $("#rj").onclick = () => dec("reject");
}


/* ---------------- briefing ---------------- */
function renderBrief() {
  const b = S.brief, el = $("#brief"); if (!b) { el.innerHTML = ""; return; }
  const sents = ui.briefAll ? b.sentences : b.sentences.slice(0, 3);
  const live = S.meta.extractor.live;
  el.innerHTML = `<div class="h"><h2>Situation briefing</h2>${chip(b.mode === "template" ? "info" : "ok", b.mode === "template" ? "Template, no model" : "Gemini, validated")}
    <span class="sub" style="margin:0">${esc(b.note)}</span><span style="flex:1"></span>
    <button class="btn" id="gembr" ${live ? "" : "disabled"} title="${live ? "Rewrite with Gemini; every sentence is checked against the cited facts" : "Set GEMINI_API_KEY and LIFELINE_EXTRACTOR=gemini"}">Write with Gemini</button></div>
    <ul>${sents.map(x => `<li>${esc(x.text)} ${evChips(x.evidence_ids)}</li>`).join("")}</ul>
    ${b.sentences.length > 3 ? `<button class="more" id="brmore">${ui.briefAll ? "Show less" : `Show all ${b.sentences.length} statements`}</button>` : ""}`;
  const g = $("#gembr"); if (g) g.onclick = () => act("/api/briefing", { llm: true });
  const m = $("#brmore"); if (m) m.onclick = () => { ui.briefAll = !ui.briefAll; renderBrief(); };
}

/* ---------------- mission playback (units) ---------------- */
const mins = () => { const o = {}; S.geo.roads.forEach(r => o[r.id] = r.minutes); return o; };
function maxT() { return Math.max(10, ...S.plan.decisions.map(d => d.end)); }
function tick(ts) {
  if (!ui.playing) return;
  if (S.impact && S.impact.needs_replan) { ui.playing = false; ui.lastTs = 0; renderTimeline(); return; }
  const dt = ui.lastTs ? (ts - ui.lastTs) / 1000 : 0; ui.lastTs = ts;
  ui.pt = Math.min(maxT(), ui.pt + dt * 9 * ui.speed); drawUnits();
  const sl = $("#tl"), lb = $("#tllab"); if (sl) sl.value = ui.pt; if (lb) lb.textContent = "T+" + Math.round(ui.pt) + " min after dispatch";
  if (ui.pt >= maxT()) { ui.playing = false; ui.lastTs = 0; renderTimeline(); return; }
  requestAnimationFrame(tick);
}
/* ---------------- timeline ---------------- */
function renderTimeline() {
  const el = $("#timeline"), now = S.timeline.now, hist = ui.mode === "hist";
  const hasPlan = S.plan.decisions.length > 0;
  const unsafe = !!(S.impact && S.impact.needs_replan);
  const approved = !!(S.approval && S.approval.state === "approved");
  const canPlay = hasPlan && !unsafe;
  if (unsafe && ui.playing) { ui.playing = false; ui.lastTs = 0; }
  const playLabel = unsafe ? "⏸ Re-plan first" : ui.playing ? "⏸ Pause" : approved ? "▶ Play" : "▶ Preview plan";
  const sub = unsafe ? "Re-plan first: this plan is affected by new evidence, so the simulation is paused." : approved ? "Teams move along the approved plan using each mission's real start, pickup and shelter times." : "Preview only: this simulates the plan. In the field, nothing moves until a person approves.";
  el.innerHTML = `<div class="top"><div class="seg" role="group" aria-label="Timeline mode"><button data-mode="play" aria-pressed="${!hist}">Mission playback</button><button data-mode="hist" aria-pressed="${hist}">Crisis history</button></div>
    ${hist ? `<input id="tl" type="range" min="0" max="${now}" step="1" value="${ui.t ?? now}" aria-label="Scenario time"><span id="tllab" class="sub" style="margin:0">${ui.hist ? "T+" + ui.hist.t + " (past)" : "T+" + now + " (live)"}</span>`
      : `<button class="btn" id="tlplay" ${canPlay ? "" : "disabled"}>${playLabel}</button><input id="tl" type="range" min="0" max="${maxT()}" step="1" value="${ui.pt}" ${canPlay ? "" : "disabled"} aria-label="Minutes after dispatch"><span id="tllab" class="sub" style="margin:0">T+${Math.round(ui.pt)} min after dispatch</span>`}</div>
    ${hist ? `<div class="track">${S.timeline.events.map(e => `<button style="left:${now ? 100 * e.at / now : 0}%" data-at="${e.at}" title="T+${e.at} ${esc(e.kind)} ${esc(e.id)} ${esc(e.text || "")}">${e.kind === "report" ? `<span class="dot ${e.status === "quarantined" ? "q" : e.status === "duplicate" || e.status === "echo" ? "d" : ""}"></span>` : `<span class="flag">${e.kind === "plan" ? "⚑ " + e.id : e.id === "approved" ? "✓" : "✕"}</span>`}</button>`).join("")}</div>` : `<p class="sub" style="margin:4px 0 0">${sub}</p>`}`;
  el.querySelectorAll("[data-mode]").forEach(b => b.onclick = () => { ui.mode = b.dataset.mode; ui.playing = false; if (ui.mode === "play") ui.hist = null; renderMap(); renderTimeline(); });
  const sl = $("#tl"), pl = $("#tlplay");
  if (pl) pl.onclick = () => { if (!canPlay) return; if (ui.pt >= maxT()) ui.pt = 0; ui.playing = !ui.playing; ui.lastTs = 0; renderTimeline(); if (ui.playing) requestAnimationFrame(tick); };
  if (sl && !hist) sl.oninput = () => { ui.pt = +sl.value; ui.playing = false; drawUnits(); $("#tllab").textContent = "T+" + Math.round(ui.pt) + " min after dispatch"; };
  if (sl && hist) sl.oninput = () => { const t = +sl.value; ui.t = t; clearTimeout(ui.dbt); ui.dbt = setTimeout(() => goTo(t), 90); };
  el.querySelectorAll("[data-at]").forEach(b => b.onclick = () => goTo(+b.dataset.at));
  const hb = $("#hbanner");
  if (ui.hist) { hb.hidden = false; hb.innerHTML = `Viewing the crisis as of <b>T+${ui.hist.t}</b> (${ui.hist.plan_version ? "plan P" + ui.hist.plan_version : "no plan yet"}), read-only <button class="btn" id="live">Back to live</button>`; $("#live").onclick = () => goTo(S.timeline.now); }
  else hb.hidden = true;
}
async function goTo(t) {
  if (t >= S.timeline.now) { ui.hist = null; ui.t = null; } else { const j = await api("/api/asof", { t }, true); if (!j) return; ui.hist = j; ui.t = t; }
  renderMap(); renderTimeline();
}
/* ---------------- intro + autoplay ---------------- */
async function autoplay() {
  if (ui.auto) return; ui.auto = true; ui.stop = false; ui.hist = null; ui.playing = false; clearFocus();
  if (S.meta.phases.some(p => p.done)) { seen = new Set(); await act("/api/reset"); }
  const wait = { 1: 3800, 2: 5200, 3: 4200, 4: 4200, 5: 2200 }, cap = $("#caption"), tabs = { 1: "plan", 2: "deps", 3: "verify", 4: "plan", 5: "compare" };
  const views = { 1: "plans", 2: "map", 3: "network", 4: "plans", 5: "plans" };
  while (S.meta.next && !ui.stop) {
    const id = S.meta.next.id, j = await act("/api/step"); if (!j) break;
    ui.tab = tabs[id]; ui.sel = null; ui.view = views[id]; render();
    if (id === 1) { await sleep(1100); const r = await act("/api/decide", { action: "approve", acknowledge: true, note: "Autoplay demo: simulated operator approval of the first plan" }); if (r) { ui.mode = "play"; ui.pt = 0; ui.playing = true; ui.lastTs = 0; ui.view = "map"; render(); requestAnimationFrame(tick); } }
    if (id === 2) ui.playing = false;
    if (id === 4) { ui.playing = false; ui.pt = 0; render(); }
    cap.hidden = false; cap.textContent = (id === 1 ? "Plan P1 built and, in this demo, approved by a simulated operator. " : "") + S.brief.sentences.slice(0, id === 2 || id === 3 ? 3 : 2).map(x => x.text).join(" ").slice(0, 330);
    for (let w = 0; w < wait[id] && !ui.stop; w += 200) await sleep(200);
  }
  ui.auto = false; ui.view = "plans"; render();
  if (!ui.stop) { cap.hidden = false; cap.textContent = "Your turn: read the warnings, acknowledge them and approve Plan P2. Teams move only after a person approves."; setTimeout(() => cap.hidden = true, 9000); } else cap.hidden = true;
}
function setupIntro() {
  let seenIntro = false; try { seenIntro = localStorage.getItem("lifeline-intro") === "1"; } catch (e) { }
  if (seenIntro || S.plan.decisions.length || new URLSearchParams(location.search).has("nointro")) return;
  const el = $("#intro"); el.hidden = false;
  const close = () => { el.hidden = true; try { localStorage.setItem("lifeline-intro", "1"); } catch (e) { } };
  $("#introgo").onclick = () => { close(); autoplay(); }; $("#introskip").onclick = close;
}

/* ---------------- evidence popover + boot ---------------- */
const _buildCity = buildCity;
buildCity = (...args) => { const c = _buildCity(...args); c.hospitals = c.hosp || []; return c; };
document.addEventListener("click", e => { const b = e.target.closest("[data-ev]"); if (b && S) setFocus("ev", b.dataset.ev); });
document.addEventListener("keydown", e => { if (e.key === "Escape") { if (!$("#netmodal").hidden) $("#netmodal").hidden = true; else if (ui.sel) clearFocus(); } });
document.addEventListener("keydown", e => {
  if (e.key !== "Enter" && e.key !== " ") return;
  const t = e.target instanceof Element ? e.target : null; if (!t) return;
  if (t.closest("button, a, input, textarea, select, summary, [contenteditable]")) return;
  const el = t.closest("[data-sel],[data-rep],[data-ent]"); if (!el || el.closest("#map")) return;
  if (!el.hasAttribute("tabindex")) return;
  e.preventDefault(); el.dispatchEvent(new MouseEvent("click", { bubbles: true, cancelable: true, view: window }));
});
function bindNav() {
  document.querySelectorAll("#mainnav [data-view]").forEach(b => b.onclick = () => setView(b.dataset.view));
  const vs = $("#viewselect"); if (vs) vs.onchange = () => setView(vs.value);
  const bind = (id, fn) => { const el = $(id); if (el) el.onclick = fn; };
  bind("#ov-map", () => setView("map")); bind("#ov-map2", () => setView("map"));
  bind("#map-overview", () => setView("overview")); bind("#plans-map", () => setView("map"));
  bind("#audit-live", () => { ui.mode = "play"; goTo(S.timeline.now); });
}
window.LIFELINE_TEST = { state: () => S, ui: () => ui, units: () => unitsNow(), net: () => netModel(), vb: () => ({ ...vb }), view: () => ui.view, setView };
window.addEventListener("load", async () => {
  bindNav();
  const netclose = $("#netclose"); if (netclose) netclose.onclick = () => { const m = $("#netmodal"); if (m) m.hidden = true; };
  try { ui.lite = localStorage.getItem("lifeline-lite") === "1"; } catch (e) { }
  let rm = matchMedia("(prefers-reduced-motion: reduce)").matches; try { const v = localStorage.getItem("lifeline-rm"); if (v !== null) rm = v === "1"; } catch (e) { }
  try { setupMapInput(); } catch (e) { console.error("map controls failed to initialise", e); }
  try { setMotion(rm); } catch (e) { console.error("motion control failed to initialise", e); }
  const zlite = $("#zlite"); if (zlite) zlite.setAttribute("aria-pressed", ui.lite);
  const j = await api("/api/state"); if (j) { S = j; S.reports.forEach(r => seen.add(r.id)); render(); setupIntro(); }
});
