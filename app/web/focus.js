"use strict";
/* Intelligent Focus Mode: one selection drives the map, network, feed, plan cards and context panel. */
const FKEY = s => s.t + ":" + s.id;
let _rel = { sig: "", info: null };
const AGENTS = { Collector: "Collector (reads reports, extracts claims)", "Evidence Verifier": "Evidence Verifier (conflicts, staleness, trust)", Planner: "Priority Analyst + Adaptive Planner", "Validity Engine": "Decision Validity Engine", Critic: "Independent Critic" };
function relatedInfo() {
  if (!ui.sel || !S) return { set: new Set(), why: [], decs: [] };
  const sig = FKEY(ui.sel) + "|" + S.plan.id + "|" + S.timeline.now + "|" + S.stats.evidence + (S.impact ? "i" : "") + (S.draft ? "d" : "");
  if (_rel.sig === sig) return _rel.info;
  const R = new Set([FKEY(ui.sel)]), why = [], decs = S.plan.decisions, ev = S.evidence, { t, id } = ui.sel;
  const addEv = ids => (ids || []).forEach(e => { R.add("ev:" + e); if (ev[e]) R.add("rep:" + ev[e].report); });
  const addDec = (d, reason) => { if (!R.has("dec:" + d.id)) why.push(`${d.id} (${tn(d.team)} → ${nm(d.zone)} → ${nm(d.shelter)}) ${reason}`); R.add("dec:" + d.id); R.add("team:" + d.team); R.add("zone:" + d.zone); R.add("shelter:" + d.shelter); d.edges.forEach(e => R.add("road:" + e)); d.deps.forEach(x => addEv(x.evidence_ids)); };
  const subj = s => Object.entries(ev).filter(([, e]) => e.subject === s).map(([i]) => i);
  if (t === "team") { decs.filter(d => d.team === id).forEach(d => addDec(d, "is assigned to this team")); addEv(subj("team:" + id)); }
  else if (t === "road") { decs.filter(d => d.edges.includes(id)).forEach(d => addDec(d, "travels on this road")); addEv(subj("road:" + id)); }
  else if (t === "zone") { decs.filter(d => d.zone === id).forEach(d => addDec(d, "serves this zone")); addEv(subj("zone:" + id)); }
  else if (t === "shelter") { decs.filter(d => d.shelter === id).forEach(d => addDec(d, "delivers people to this shelter")); addEv(subj("shelter:" + id)); }
  else if (t === "dec") { const d = decs.find(x => x.id === id) || (S.draft && S.draft.decisions.find(x => x.id === id)); if (d && d.deps) addDec(d, "is the selected decision"); else if (d) { R.add("team:" + d.team); d.route.forEach(n => { if (n[0] === "Z") R.add("zone:" + n); if (n[0] === "S") R.add("shelter:" + n); }); } }
  else if (t === "ev") { const e = ev[id]; if (e) { R.add(e.subject); R.add("rep:" + e.report); decs.filter(d => d.deps.some(x => x.evidence_ids.includes(id) || x.subject === e.subject)).forEach(d => addDec(d, `depends on ${e.subject}`)); } }
  else if (t === "rep") { Object.entries(ev).filter(([, e]) => e.report === id).forEach(([i, e]) => { R.add("ev:" + i); R.add(e.subject); decs.filter(d => d.deps.some(x => x.subject === e.subject)).forEach(d => addDec(d, `relies on ${e.subject}, reported here`)); }); }
  else if (t === "agent") {
    if (id === "Collector") { Object.entries(ev).forEach(([i, e]) => { R.add("ev:" + i); R.add("rep:" + e.report); }); why.push("Collector produced every evidence item and every report entry."); }
    if (id === "Evidence Verifier") S.conflicts.forEach(c => { R.add(c.subject); addEv(c.evidence_ids); why.push(`${c.subject} is disputed`); });
    if (id === "Planner") decs.forEach(d => addDec(d, "was planned by the planner"));
    if (id === "Validity Engine" && S.impact) { S.impact.changes.forEach(c => { R.add(c.subject); addEv(c.evidence_ids); }); decs.filter(d => d.impact && d.impact.status !== "unchanged").forEach(d => addDec(d, `was re-checked (${d.impact.status})`)); }
    if (id === "Critic" && S.review) [...new Set(S.review.violations.map(v => v.decision))].forEach(did => { const d = decs.find(x => x.id === did); if (d) addDec(d, "has a critic violation"); });
  }
  if (S.draft && ["road", "zone", "team", "shelter", "dec", "ev", "rep"].includes(t)) S.draft.decisions.filter(d => !d.kept && (R.has("zone:" + d.route.find(n => n[0] === "Z")) || R.has("team:" + d.team))).forEach(d => { R.add("dec:" + d.id); why.push(`Draft ${d.id} (${tn(d.team)}, ${d.people} people) is a proposed alternative`); });
  _rel = { sig, info: { set: R, why, decs: decs.filter(d => R.has("dec:" + d.id)) } };
  return _rel.info;
}
const relatedSet = () => relatedInfo().set;
function setFocus(t, id) { ui.sel = ui.sel && ui.sel.t === t && ui.sel.id === id ? null : { t, id }; applyFocus(); renderCtx(); }
function clearFocus() { ui.sel = null; applyFocus(); renderCtx(); }
function applyFocus() {
  const R = ui.sel ? relatedSet() : null, me = ui.sel ? FKEY(ui.sel) : "";
  $("#map").classList.toggle("focus", !!ui.sel); document.body.classList.toggle("focusing", !!ui.sel);
  document.querySelectorAll("[data-ent]").forEach(el => { const on = !R || R.has(el.dataset.ent); el.classList.toggle("dim", !on); el.classList.toggle("rel", !!R && on); el.classList.toggle("sel", el.dataset.ent === me); });
  document.querySelectorAll("[data-e1]").forEach(el => { const on = !R || (R.has(el.dataset.e1) && R.has(el.dataset.e2)); el.classList.toggle("dim", !on); el.classList.toggle("rel", !!R && on); });
  $("#zexit").hidden = !ui.sel;
}
function evLine(e, id) { const x = S.evidence[e]; return x ? `<div class="mute">${chip("info", id || e)} ${esc(SRC[x.source_class] || x.source_class)} ${esc(x.source_id)} T+${x.at}: “${esc(x.quote)}”</div>` : ""; }
function renderCtx() {
  const el = $("#ctx"); if (!ui.sel || !S) { el.hidden = true; el.innerHTML = ""; return; }
  const { t, id } = ui.sel, info = relatedInfo(), dec = S.plan.decisions; let title = "", body = "";
  const dl = ds => ds.map(d => `<div class="tr"><div class="h"><b>${d.id}</b> ${esc(tn(d.team))} → ${esc(nm(d.zone))} → ${esc(nm(d.shelter))} · ${d.people} ${stChip(dst(d))}</div><div class="mute">T+${d.start} to T+${d.end}</div>${d.impact ? d.impact.reasons.map(r => `<div class="mute">${esc(r.text)}</div>`).join("") : ""}</div>`).join("");
  if (t === "team") { const x = S.teams.find(a => a.id === id); title = `Team ${x.name}`; body = `<div>${chip(x.available ? "ok" : "bad", x.available ? "▲ Available" : "✕ Unavailable")} carries ${x.capacity}, base ${esc(nm(x.base))} ${x.note ? `<div class="mute">${esc(x.note)}</div>` : ""}</div><h2>Missions</h2>${dl(dec.filter(d => d.team === id)) || '<p class="sub">No missions.</p>'}`; }
  else if (t === "road") { const x = S.geo.roads.find(a => a.id === id); title = `Road ${id} · ${x.name}`; const dd = dec.filter(d => d.edges.includes(id)); body = `<div>${chip(stateOf(x) === "open" ? "ok" : stateOf(x) === "closed" ? "bad" : "warn", stateOf(x))} ${x.note ? `<span class="mute">${esc(x.note)}</span>` : ""}</div>${x.evidence_ids.map(e => evLine(e)).join("")}<h2>Decisions that depend on it (${dd.length})</h2>${dl(dd) || '<p class="sub">No current mission uses this road.</p>'}${S.draft && stateOf(x) !== "open" ? '<p class="sub">Violet routes show the draft alternatives.</p>' : ""}`; }
  else if (t === "zone") { const z = S.zones.find(a => a.id === id); title = z.name; body = `<div>${chip(z.tier === 1 ? "bad" : z.tier === 2 ? "warn" : "info", z.tier ? "P" + z.tier : "no tier")} ${z.people ?? "?"} people (${z.state}), ${z.vulnerable} vulnerable, water ${z.hazard}; planned ${z.covered}</div>${z.unserved ? `<div class="mute">Not served: ${esc(z.unserved.reason)}</div>` : ""}<h2>Missions</h2>${dl(dec.filter(d => d.zone === id)) || '<p class="sub">None.</p>'}`; }
  else if (t === "shelter") { const s = S.shelters.find(a => a.id === id); title = s.name; body = `<div>${chip(s.committed > s.free ? "bad" : "ok", `${s.committed}/${s.free} planned`)} free places ${s.free} (${s.state}) ${s.note ? `<div class="mute">${esc(s.note)}</div>` : ""}</div><h2>Missions</h2>${dl(dec.filter(d => d.shelter === id)) || '<p class="sub">None.</p>'}`; }
  else if (t === "dec") { const d = dec.find(a => a.id === id); if (d) { title = `Decision ${d.id}`; body = `<div>${stChip(dst(d))} ${esc(d.rationale)}</div><div class="mute">Route: ${d.route.map(n => esc(nm(n))).join(" → ")}</div><h2>Valid only while</h2><ul>${d.tripwires.map(x => `<li>${esc(x)}</li>`).join("")}</ul>${d.warnings.map(w => `<div class="n">⚠ ${esc(w)}</div>`).join("")}`; } else { title = `Draft ${id}`; body = '<p class="sub">Proposed by the planner; not applied until a person accepts.</p>'; } }
  else if (t === "ev") { const e = S.evidence[id]; title = `Evidence ${id}`; body = e ? `${evLine(id)}<div class="mute">About ${esc(e.subject)}, report ${esc(e.report)}</div>` : ""; }
  else if (t === "rep") { const r = S.reports.find(a => a.id === id); title = `Report ${id}`; body = r ? `<p>${esc(r.text)}</p><div class="claims">${r.claims.map(c => chip("info", esc(label(c.subject, c.attr, c.value)))).join("")}</div>${r.note ? `<div class="n">${esc(r.note)}</div>` : ""}` : ""; }
  else if (t === "agent") { title = AGENTS[id] || id; body = `<p class="sub">Highlights what this agent produced or touched right now.</p>`; }
  el.hidden = false;
  el.innerHTML = `<div class="ctxh"><b>${esc(title)}</b><button class="btn" id="ctxx" aria-label="Exit focus mode">✕ Exit focus</button></div><div class="ctxb">${body}${info.why.length ? `<h2>Why these are linked</h2><ul>${info.why.slice(0, 8).map(w => `<li>${esc(w)}</li>`).join("")}</ul>` : ""}</div>`;
  $("#ctxx").onclick = clearFocus;
}
