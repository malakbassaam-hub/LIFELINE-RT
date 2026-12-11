"use strict";
/* Living digital-twin map: layers, roads/bridges, zones, shelters, depots, routes, units, FX, zoom/pan. */
let CITY = null, citySig = "";
const VB0 = { x: 0, y: 0, w: 1044, h: 800 }; let vb = { ...VB0 };
const gz = (id) => node(id);
const lp = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t];
function initMap() {
  const svg = $("#map"), sig = (ui.lite ? "L" : "H") + S.geo.nodes.length;
  if (citySig === sig) return; citySig = sig;
  CITY = buildCity(S.geo, ui.lite);
  const items = CITY.bldgs.map(b => ({ k: b.x + b.y, s: boxSvg(b, ui.lite) })).concat(CITY.trees.map(t => ({ k: t.x + t.y, s: treeSvg(t) }))).sort((a, b) => a.k - b.k);
  svg.setAttribute("viewBox", `${vb.x} ${vb.y} ${vb.w} ${vb.h}`);
  svg.innerHTML = `<defs>
    <linearGradient id="gplate" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#14304b"/><stop offset="1" stop-color="#0d1f33"/></linearGradient>
    <linearGradient id="water" x1="0" y1="0" x2="1" y2="0"><stop offset="0" stop-color="#153d6b"/><stop offset="0.5" stop-color="#1b4f86"/><stop offset="1" stop-color="#2573b5"/></linearGradient>
    <linearGradient id="riverflow" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#3a7abd" stop-opacity=".4"/><stop offset="0.5" stop-color="#5aa3d6" stop-opacity=".6"/><stop offset="1" stop-color="#3a7abd" stop-opacity=".4"/></linearGradient>
    <radialGradient id="flood"><stop offset="0" stop-color="#60A5FA" stop-opacity=".45"/><stop offset="1" stop-color="#60A5FA" stop-opacity=".08"/></radialGradient>
    <radialGradient id="floodpulse"><stop offset="0" stop-color="#60A5FA" stop-opacity=".35"/><stop offset="0.7" stop-color="#60A5FA" stop-opacity=".1"/><stop offset="1" stop-color="#60A5FA" stop-opacity="0"/></radialGradient>
    <linearGradient id="roof-res" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#6b5b4a"/><stop offset="0.6" stop-color="#5a4a3a"/><stop offset="1" stop-color="#4a3d2e"/></linearGradient>
    <linearGradient id="roof-com" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4a4a5a"/><stop offset="0.6" stop-color="#3d3d4d"/><stop offset="1" stop-color="#2e2e3e"/></linearGradient>
    <linearGradient id="roof-hosp" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#c8d8e8"/><stop offset="0.5" stop-color="#a8c8e0"/><stop offset="1" stop-color="#88b8d8"/></linearGradient>
    <linearGradient id="roof-shelter" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d4a84a"/><stop offset="0.6" stop-color="#c4983a"/><stop offset="1" stop-color="#b4882a"/></linearGradient>
    <linearGradient id="bridge-deck" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5a5a5a"/><stop offset="0.5" stop-color="#4a4a4a"/><stop offset="1" stop-color="#3a3a3a"/></linearGradient>
    <filter id="glow" x="-20%" y="-20%" width="140%" height="140%"><feGaussianBlur stdDeviation="3" result="b"/><feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge></filter>
    <filter id="softshadow" x="-50%" y="-50%" width="200%" height="200%"><feDropShadow dx="2" dy="4" stdDeviation="3" flood-color="#000" flood-opacity=".3"/></filter>
    <filter id="water-shimmer" x="-20%" y="-20%" width="140%" height="140%"><feTurbulence type="fractalNoise" baseFrequency="0.02" numOctaves="3" result="noise"/><feDisplacementMap in="SourceGraphic" in2="noise" scale="1.5" xChannelSelector="R" yChannelSelector="G"/></filter>
    <pattern id="roof-tiles" patternUnits="userSpaceOnUse" width="8" height="8"><rect width="8" height="8" fill="none"/><path d="M0 8 L8 0" stroke="rgba(0,0,0,0.08)" stroke-width="0.5"/></pattern>
    <pattern id="roof-shingles" patternUnits="userSpaceOnUse" width="12" height="6"><rect width="12" height="6" fill="none"/><path d="M0 6 L12 0" stroke="rgba(0,0,0,0.1)" stroke-width="0.5"/></pattern>
  </defs>
  <g id="g0">${groundSvg(CITY)}</g>
  <g id="g-river" class="river-layer"></g>
  <g id="g1"></g><g id="g2">${items.map(i => i.s).join("")}</g><g id="g3"></g><g id="g4"></g><g id="g5"></g>`;
  renderRiverLayer();
}
const ring = (x, y, r, n = 28) => Array.from({ length: n }, (_, i) => P(x + Math.cos(i / n * 6.2832) * r, y + Math.sin(i / n * 6.2832) * r, 0));
const entPos = (subject) => { const [k, id] = subject.split(":"); if (k === "road") { const r = S.geo.roads.find(x => x.id === id), a = gz(r.a), b = gz(r.b); return [(a.x + b.x) / 2, (a.y + b.y) / 2]; }
  if (k === "team") { const n = gz(S.teams.find(t => t.id === id).base); return [n.x, n.y]; } const n = gz(id); return [n.x, n.y]; };

function renderRiverLayer() {
  if (ui.lite) return;
  const svg = $("#g-river");
  if (!svg || !S.geo.river) return;
  const pts = S.geo.river.map(p => P(p[0], p[1], 2)).join(" ");
  const w = 80;
  svg.innerHTML = `
    <polyline points="${pts}" fill="none" stroke="url(#water)" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round" filter="url(#water-shimmer)"/>
    <polyline points="${pts}" fill="none" stroke="url(#riverflow)" stroke-width="${w * 0.6}" stroke-linecap="round" stroke-linejoin="round" opacity="0.6">
      <animate attributeName="stroke-dashoffset" values="0;100" dur="8s" repeatCount="indefinite"/>
    </polyline>
    <polyline points="${pts}" fill="none" stroke="#3a7abd" stroke-width="${w * 0.3}" stroke-linecap="round" stroke-linejoin="round" opacity="0.3"/>
  `;
}

function stateOf(r) { return r.state === "verified" || r.state === "unverified" ? (r.value === "closed" ? "closed" : "open") : r.state; }
function renderMap() {
  initMap(); const M = view(), N = gz, ht = ui.hist;
  const imp = !ht && S.impact && S.impact.needs_replan ? S.impact : null, sig = imp ? imp.changes.map(c => c.subject + c.after).join("|") : "";
  if (sig && ui.animSig !== sig) { ui.animSig = sig; ui.animUntil = Date.now() + 6500; } if (!sig) ui.animSig = "";
  const anim = !!sig && Date.now() < ui.animUntil;
  const order = {}; if (imp) imp.changes.forEach((c, i) => c.affected.forEach(id => { if (!(id in order)) order[id] = i; }));
  /* ---- g1: roads, bridges, flood ---- */
  const bridge = {}; CITY.bridges.forEach(b => bridge[b.id] = b);
  let g1 = "", pins = "";
  M.zones.filter(z => z.hazard === "rising").forEach(z => { const rr = 62 + Math.min(40, (z.people || 10) * .9);
    g1 += `<g data-ent="zone:${z.id}" class="flood"><polygon points="${pts(ring(z.x, z.y, rr))}" fill="url(#floodpulse)" stroke="#60A5FA" stroke-opacity=".5" stroke-dasharray="5 5"/><animate attributeName="fill-opacity" values="0.15;0.35;0.15" dur="3s" repeatCount="indefinite"/></g>`; });
  M.roads.forEach(r => {
    const a = N(r.a), b = N(r.b), A = P(a.x, a.y), B = P(b.x, b.y), st = stateOf(r), br = bridge[r.id], line = (st2, w, col, op, dash = "") => `<polyline points="${pts([A, B])}" fill="none" stroke="${col}" stroke-width="${w}" stroke-opacity="${op}" stroke-linecap="round" ${dash ? `stroke-dasharray="${dash}"` : ""}/>`;
    let s = line(0, 16, "#0a1520", 1) + line(0, 12, st === "stale" ? "#2a3a4d" : "#324558", 1) + line(0, 1.5, "#8a9eb0", .25, "8 10");
    if (st === "closed") s += line(0, 12, "#FF5263", .7, "5 5"); else if (st === "disputed") s += line(0, 12, "#FFB547", .7, "12 7");
    if (br) { const p0 = P(a.x + (b.x - a.x) * br.t0, a.y + (b.y - a.y) * br.t0, 7), p1 = P(a.x + (b.x - a.x) * br.t1, a.y + (b.y - a.y) * br.t1, 7), q0 = P(a.x + (b.x - a.x) * br.t0, a.y + (b.y - a.y) * br.t0, 0), q1 = P(a.x + (b.x - a.x) * br.t1, a.y + (b.y - a.y) * br.t1, 0);
      s += `<polyline points="${pts([q0, q1])}" stroke="#000" stroke-opacity=".25" stroke-width="16" stroke-linecap="round"/>
      <polyline points="${pts([p0, p1])}" stroke="url(#bridge-deck)" stroke-width="16" stroke-linecap="round"/>
      <polyline points="${pts([p0, p1])}" stroke="${st === "closed" ? "#FF5263" : st === "disputed" ? "#FFB547" : "#4a6078"}" stroke-width="10" stroke-linecap="round" ${st === "open" ? "" : 'stroke-dasharray="5 5"'}/>
      <polyline points="${pts([p0, p1])}" stroke="#ffffff" stroke-width="1.5" stroke-opacity="0.15" stroke-linecap="round" stroke-dasharray="20 10"/>`; }
    g1 += `<g class="road" data-ent="road:${r.id}" data-state="${st}" tabindex="0" role="button" aria-label="Road ${r.id} ${esc(r.name)}: ${st}"><title>${r.id} ${esc(r.name)}${br ? " (bridge)" : ""}: ${st}${r.note ? " - " + esc(r.note) : ""}</title>${s}</g>`;
    if (st !== "open") { const m = lp(A, B, .5), col = st === "closed" ? "#FF5263" : st === "disputed" ? "#FFB547" : "#8aa0b6", ic = st === "closed" ? "✕" : st === "disputed" ? "?" : "◷";
      pins += `<g class="rpin" data-ent="road:${r.id}"><circle cx="${m[0]}" cy="${m[1] - 14}" r="11" fill="#091522" stroke="${col}" stroke-width="2.5"/><text x="${m[0]}" y="${m[1] - 10}" text-anchor="middle" font-size="13" font-weight="700" fill="${col}">${ic}</text><text x="${m[0]}" y="${m[1] + 6}" text-anchor="middle" font-size="9.5" fill="#cfe0f3">${r.id}</text></g>`; }
  });
  $("#g1").innerHTML = g1;
  /* ---- g3: routes, depots, shelters, zones ---- */
  let routes = "";
  M.decisions.forEach(d => {
    const s = dst(d), col = { invalid: "#FF5263", blocked_unverified: "#FFB547", retime: "#60A5FA", stale_risk: "#FFB547" }[s] || "#43E5CA", bad = s === "invalid" || s === "blocked_unverified";
    const pp = d.route.map(id => P(N(id).x, N(id).y, 4)), delay = 650 + (order[d.id] ?? 0) * 170;
    routes += `<g class="rt" data-ent="dec:${d.id}" data-route="${d.route.join(",")}" data-status="${s}">
      <polyline points="${pts(pp)}" fill="none" stroke="${col}" stroke-opacity=".12" stroke-width="14" stroke-linecap="round" stroke-linejoin="round"/>
      <polyline class="route ${bad ? (anim ? "hit" : "") : "flow"}" ${bad && anim ? `style="animation-delay:${delay}ms"` : ""} points="${pts(pp)}" stroke="${col}" stroke-width="5" ${bad ? 'stroke-dasharray="3 10"' : ""} opacity="${bad ? .9 : .85}"/></g>`;
  });
  if (!ht && S.draft) S.draft.decisions.filter(d => !d.kept).forEach((d, i) => { const pp = d.route.map(id => P(N(id).x, N(id).y, 5));
    routes += `<g class="rt ghost" data-ent="dec:${d.id}" data-route="${d.route.join(",")}"><polyline pathLength="100" class="draw" style="animation-delay:${900 + i * 140}ms" points="${pts(pp)}" fill="none" stroke="#B69BFF" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round" filter="url(#glow)"><title>Draft ${d.id}: ${esc(tn(d.team))}, ${d.people} people (not applied)</title></polyline></g>`; });
  let depots = "";
  S.geo.nodes.filter(n => n.type === "depot").forEach(n => {
    depots += `<g class="bld" data-ent="depot:${n.id}"><title>${esc(n.name)} (team base)</title>${depotSvg(n.x, n.y)}<text x="${P(n.x, n.y, 36)[0]}" y="${P(n.x, n.y, 36)[1]}" text-anchor="middle" font-size="11" fill="#cfe0f3">${esc(n.name)}</text></g>`; });
  let shel = "";
  M.shelters.forEach(s => { const over = s.committed > s.free, pct = s.free ? Math.min(1, s.committed / s.free) : (s.committed ? 1 : 0), [px, py] = P(s.x, s.y, 62), w = 80;
    shel += `<g class="node" data-ent="shelter:${s.id}" tabindex="0" role="button" aria-label="${esc(s.name)} ${s.committed} of ${s.free}"><title>${esc(s.name)}: ${s.free} free places (${s.state}), ${s.committed} planned${s.note ? " - " + esc(s.note) : ""}</title>
      ${shelterSvg(s.x, s.y)}<line x1="${px}" y1="${py + 8}" x2="${px}" y2="${P(s.x, s.y, 30)[1]}" stroke="#60A5FA" stroke-opacity=".7" stroke-width="2"/>
      <rect x="${px - w / 2}" y="${py - 15}" width="${w}" height="28" rx="8" fill="#091522" stroke="${over ? "#FF5263" : "#60A5FA"}" stroke-width="2"/>
      <text x="${px}" y="${py}" text-anchor="middle" font-size="12" font-weight="700" fill="#F3F7FF">⌂ ${s.id} ${s.committed}/${s.free}</text>
      <rect x="${px - w / 2 + 8}" y="${py + 6}" width="${w - 16}" height="5" rx="2.5" fill="#1b3350"/><rect x="${px - w / 2 + 8}" y="${py + 6}" width="${(w - 16) * pct}" height="5" rx="2.5" fill="${over ? "#FF5263" : "#43E5CA"}"/>
      <text x="${px}" y="${py + 26}" text-anchor="middle" font-size="10.5" fill="#cfe0f3">${esc(s.name)}</text></g>`; });
  let zon = "";
  M.zones.forEach(z => { const r = z.seen ? 20 + Math.sqrt(z.people || 8) * 1.6 : 16, un = z.unserved, ok = z.people && z.covered >= z.people, col = !z.seen ? "#4a6580" : un ? "#FF5263" : ok ? "#43E5CA" : "#FFB547", [px, py] = P(z.x, z.y, 58);
    zon += `<g class="node zone" data-ent="zone:${z.id}" data-x="${z.x}" data-y="${z.y}" tabindex="0" role="button" aria-label="${esc(z.name)}: ${z.people ?? "unknown"} people"><title>${esc(z.name)}: ${z.people ?? "head-count unknown"} people (${z.state}), ${z.vulnerable} vulnerable, water ${z.hazard}. Planned ${z.covered}.${un ? " Unserved: " + esc(un.reason) : ""}</title>
      <polygon points="${pts(ring(z.x, z.y, r))}" fill="${col}" fill-opacity=".12" stroke="${col}" stroke-width="3" ${un ? 'stroke-dasharray="5 4"' : ""} filter="url(#softshadow)"/><line x1="${px}" y1="${py + 14}" x2="${P(z.x, z.y)[0]}" y2="${P(z.x, z.y)[1]}" stroke="${col}" stroke-opacity=".8" stroke-width="2"/>
      <rect x="${px - 24}" y="${py - 14}" width="48" height="28" rx="9" fill="#091522" stroke="${col}" stroke-width="2.5" ${un ? 'stroke-dasharray="4 3"' : ""}/>
      <text x="${px}" y="${py + 6}" text-anchor="middle" font-size="16" font-weight="700" fill="#F3F7FF">${z.people ?? "?"}</text>
      ${z.tier ? `<rect x="${px + 14}" y="${py - 24}" width="28" height="16" rx="5" fill="${z.tier === 1 ? "#FF5263" : z.tier === 2 ? "#FFB547" : "#60A5FA"}"/><text x="${px + 28}" y="${py - 12}" text-anchor="middle" font-size="11" font-weight="700" fill="#091522" style="stroke:none">P${z.tier}</text>` : ""}
      <text x="${px}" y="${py + 29}" text-anchor="middle" font-size="12" fill="#e2edf9">${esc(z.name)}</text>${z.seen && z.people ? `<text x="${px}" y="${py + 42}" text-anchor="middle" font-size="10.5" fill="${col}">${z.covered}/${z.people} planned</text>` : ""}</g>`; });
  /* FX: impact pulses + pings for new reports */
  let fx = "";
  if (anim) imp.changes.forEach((c, i) => { const [x, y] = entPos(c.subject), [px, py] = P(x, y, 6); fx += `<circle class="pulse" cx="${px}" cy="${py}" r="18" style="animation-delay:${i * 170}ms"/>`; });
  (ui.fresh || []).slice(0, 4).forEach((rep, i) => { const c = (S.reports.find(r => r.id === rep) || { claims: [] }).claims[0]; if (!c) return; const [x, y] = entPos(c.subject), [px, py] = P(x, y, 6); fx += `<circle class="ping" cx="${px}" cy="${py}" r="16" style="animation-delay:${i * 200}ms"/>`; }); ui.fresh = [];
  $("#g3").innerHTML = routes + depots + shel + zon + pins;
  $("#g5").innerHTML = fx;
  drawUnits(); applyFocus(); renderCtx();
  $("#legend").innerHTML = `<span><i class="sw" style="background:#324558"></i>Open road</span><span><i class="sw" style="background:repeating-linear-gradient(90deg,#FF5263 0 4px,#324558 4px 8px)"></i>✕ Closed</span><span><i class="sw" style="background:repeating-linear-gradient(90deg,#FFB547 0 8px,#324558 8px 12px)"></i>? Disputed (unusable until verified)</span><span><i class="sw" style="background:#43E5CA"></i>Planned route</span><span><i class="sw" style="background:#FF5263"></i>Route no longer valid</span><span><i class="sw" style="background:#B69BFF"></i>Draft re-plan</span><span class="mute">Roads, zones, shelters, teams and routes are engine data. Buildings, trees and hospitals are illustrative scenery. Synthetic city; unit motion is the plan in simulation, not field tracking.</span>`;
}
/* ---- units: positions derived from mission times (engine plan), heading from route direction ---- */
function groundPos(d, m, mm) { const cum = [0]; d.edges.forEach((e, i) => cum.push(cum[i] + mm[e]));
  let i = 0; while (i < cum.length - 2 && m > cum[i + 1]) i++;
  const f = cum[i + 1] > cum[i] ? Math.min(1, Math.max(0, (m - cum[i]) / (cum[i + 1] - cum[i]))) : 0, a = gz(d.route[i]), b = gz(d.route[i + 1]);
  return { x: a.x + (b.x - a.x) * f, y: a.y + (b.y - a.y) * f, hx: b.x - a.x, hy: b.y - a.y }; }
function teamState(t, time) {
  const mm = mins(), base = gz(t.base);
  const hold = S.impact && S.impact.needs_replan, ds = S.plan.decisions.filter(d => d.team === t.id && (hold || !(d.impact && (d.impact.status === "invalid" || d.impact.status === "blocked_unverified")))).sort((a, b) => a.start - b.start);
  let st = { x: base.x, y: base.y, hx: 1, hy: 0, carry: 0, did: null };
  for (const d of ds) {
    const zi = d.route.indexOf(d.zone), cum = d.edges.reduce((a, e, i) => (a.push(a[i] + mm[e]), a), [0]), pick = d.start + cum[zi];
    if (time < d.start) break;
    if (time <= pick) { st = { ...groundPos(d, time - d.start, mm), carry: 0, did: d.id }; break; }
    if (time <= pick + 5) { const z = gz(d.zone); st = { x: z.x, y: z.y, hx: st.hx, hy: st.hy, carry: 0, did: d.id }; break; }
    if (time <= d.eta_dropoff) { st = { ...groundPos(d, cum[zi] + (time - pick - 5), mm), carry: d.people, did: d.id }; break; }
    const sh = gz(d.shelter); st = { x: sh.x, y: sh.y, hx: st.hx, hy: st.hy, carry: 0, did: null };
  }
  return st;
}
function unitsNow() { if (!S || ui.hist) return []; return S.teams.filter(t => t.available).map(t => ({ team: t.id, ...teamState(t, ui.mode === "play" ? ui.pt : 0) })); }
function drawUnits() {
  const g = $("#g4"); if (!g) return;
  const us = unitsNow(), grp = {}; us.forEach(u => { const k = Math.round(u.x) + "," + Math.round(u.y); (grp[k] = grp[k] || []).push(u); });
  us.forEach(u => { const a = grp[Math.round(u.x) + "," + Math.round(u.y)]; u.off = (a.indexOf(u) - (a.length - 1) / 2) * 38; });
  g.innerHTML = us.map(u => { const [px0, py] = P(u.x, u.y, 6), px = px0 + u.off, [qx, qy] = P(u.x + u.hx * .02, u.y + u.hy * .02, 6), ang = Math.atan2(qy - py, qx - px) * 57.3, t = S.teams.find(x => x.id === u.team);
    return `<g class="unit" data-ent="team:${u.team}" data-gx="${u.x.toFixed(2)}" data-gy="${u.y.toFixed(2)}" data-team="${u.team}" tabindex="0" role="button" aria-label="Team ${esc(t.name)}" transform="translate(${px.toFixed(1)},${py.toFixed(1)})"><title>Team ${esc(t.name)} at T+${Math.round(ui.mode === "play" ? ui.pt : 0)}${u.carry ? `, carrying ${u.carry}` : ""}</title>
      <ellipse cy="6" rx="14" ry="5" fill="#000" opacity=".25"/>
      <g transform="rotate(${ang.toFixed(0)})"><rect x="-12" y="-6" width="24" height="12" rx="4" fill="#43E5CA" stroke="#091522" stroke-width="1.5" filter="url(#softshadow)"/><rect x="3" y="-4" width="8" height="8" rx="2" fill="#091522" opacity=".7"/><rect x="-10" y="-2" width="6" height="4" rx="1" fill="#60A5FA" opacity=".6"/></g>
      <rect x="-18" y="-28" width="36" height="16" rx="6" fill="#091522" stroke="#43E5CA" stroke-width="1.5"/><text y="-16" text-anchor="middle" font-size="11" font-weight="700" fill="#F3F7FF">${u.team}${u.carry ? " · " + u.carry : ""}</text></g>`; }).join("");
  applyFocusUnits();
}
function applyFocusUnits() { if (!ui.sel) return; const R = relatedSet(); $("#g4").querySelectorAll("[data-ent]").forEach(el => { const on = R.has(el.dataset.ent); el.classList.toggle("dim", !on); el.classList.toggle("rel", on); }); }
/* ---- zoom / pan ---- */
function setVB() { $("#map").setAttribute("viewBox", `${vb.x.toFixed(1)} ${vb.y.toFixed(1)} ${vb.w.toFixed(1)} ${vb.h.toFixed(1)}`); }
function zoomBy(f, cx, cy) { const nw = Math.max(300, Math.min(1044, vb.w * f)), k = nw / vb.w; cx = cx ?? vb.x + vb.w / 2; cy = cy ?? vb.y + vb.h / 2;
  vb = { x: cx - (cx - vb.x) * k, y: cy - (cy - vb.y) * k, w: nw, h: vb.h * k }; clampVB(); setVB(); }
function clampVB() { vb.x = Math.max(-150, Math.min(1194 - vb.w, vb.x)); vb.y = Math.max(-100, Math.min(900 - vb.h, vb.y)); }
function resetView() { vb = { ...VB0 }; setVB(); }
function fitToCity() {
  const svg = $("#map");
  if (!svg || !CITY) return;
  const cities = CITY.bldgs.concat(CITY.trees);
  if (!cities.length) return;
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
  cities.forEach(c => { minX = Math.min(minX, c.x); minY = Math.min(minY, c.y); maxX = Math.max(maxX, c.x); maxY = Math.max(maxY, c.y); });
  const pad = 40;
  vb = { x: minX - pad, y: minY - pad, w: (maxX - minX) + pad * 2, h: (maxY - minY) + pad * 2 };
  const aspect = vb.w / vb.h;
  const svgAspect = 1044 / 800;
  if (aspect > svgAspect) { vb.h = vb.w / svgAspect; } else { vb.w = vb.h * svgAspect; }
  setVB(); }
function setupMapInput() {
  const svg = $("#map"); let drag = null, moved = false;
  svg.addEventListener("wheel", e => { e.preventDefault(); const r = svg.getBoundingClientRect(), cx = vb.x + (e.clientX - r.left) / r.width * vb.w, cy = vb.y + (e.clientY - r.top) / r.height * vb.h; zoomBy(e.deltaY < 0 ? .85 : 1.18, cx, cy); }, { passive: false });
  svg.addEventListener("pointerdown", e => { drag = { x: e.clientX, y: e.clientY, vx: vb.x, vy: vb.y }; moved = false; });
  svg.addEventListener("pointermove", e => { if (!drag) return; const r = svg.getBoundingClientRect(), dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 5) moved = true; if (moved) { vb.x = drag.vx - dx / r.width * vb.w; vb.y = drag.vy - dy / r.height * vb.h; clampVB(); setVB(); } });
  const end = () => { drag = null; setTimeout(() => moved = false, 0); }; svg.addEventListener("pointerup", end); svg.addEventListener("pointerleave", end);
  svg.addEventListener("click", e => { if (moved) return; const el = e.target.closest("[data-ent]"); if (el) { const [t, id] = el.dataset.ent.split(/:(.+)/); if (["road", "zone", "shelter", "team", "dec"].includes(t)) { setFocus(t, id); return; } } if (ui.sel) clearFocus(); });
  svg.addEventListener("keydown", e => { if (e.key === "Enter") { const el = e.target.closest("[data-ent]"); if (el) { const [t, id] = el.dataset.ent.split(/:(.+)/); setFocus(t, id); } } });
  const on = (sel, fn) => { const el = $(sel); if (el) el.onclick = fn; };
  on("#zin", () => zoomBy(.8)); on("#zout", () => zoomBy(1.25)); on("#zreset", resetView); on("#zfit", fitToCity);
  on("#zfull", () => { const w = $("#mapwrap"); if (document.fullscreenElement) document.exitFullscreen(); else if (w.requestFullscreen) w.requestFullscreen().catch(() => toast("Fullscreen is not available in this browser.")); });
  on("#zexit", clearFocus);
  on("#zlite", () => { ui.lite = !ui.lite; try { localStorage.setItem("lifeline-lite", ui.lite ? "1" : "0"); } catch (e) { } $("#zlite").setAttribute("aria-pressed", ui.lite); renderMap(); });
  on("#zmotion", () => setMotion(!document.documentElement.classList.contains("rm")));
  const zspeed = $("#zspeed"); if (zspeed) zspeed.onchange = e => ui.speed = +e.target.value;
}
function setMotion(rm) { document.documentElement.classList.toggle("rm", rm); try { localStorage.setItem("lifeline-rm", rm ? "1" : "0"); } catch (e) { } const z = $("#zmotion"); if (z) z.setAttribute("aria-pressed", rm); }

/* ---- Enhanced building & scenery SVG generators ---- */
function depotSvg(x, y) {
  const bx = P(x, y, 0), by = P(x, y, 0);
  return `<g transform="translate(${bx[0] - 25},${by[1] - 35})" filter="url(#softshadow)">
    <rect x="0" y="15" width="50" height="25" rx="3" fill="#3a3a3a" stroke="#4a4a4a" stroke-width="1.5"/>
    <rect x="5" y="18" width="12" height="18" rx="2" fill="#2a2a2a" stroke="#444" stroke-width="1"/>
    <rect x="19" y="18" width="12" height="18" rx="2" fill="#2a2a2a" stroke="#444" stroke-width="1"/>
    <rect x="33" y="18" width="12" height="18" rx="2" fill="#2a2a2a" stroke="#444" stroke-width="1"/>
    <rect x="8" y="0" width="34" height="18" rx="2" fill="url(#roof-com)"/>
    <rect x="12" y="3" width="8" height="8" rx="1.5" fill="#ff4444" opacity=".9"/>
    <rect x="30" y="3" width="8" height="8" rx="1.5" fill="#ff4444" opacity=".9"/>
    <line x1="25" y1="0" x2="25" y2="18" stroke="#fff" stroke-opacity=".15" stroke-width="1"/>
    <line x1="0" y1="15" x2="50" y2="15" stroke="#fff" stroke-opacity=".1" stroke-width="1"/>
  </g>`;
}

function shelterSvg(x, y) {
  const bx = P(x, y, 0), by = P(x, y, 0);
  return `<g transform="translate(${bx[0] - 28},${by[1] - 38})" filter="url(#softshadow)">
    <rect x="2" y="22" width="52" height="20" rx="3" fill="#3d3528" stroke="#5d5038" stroke-width="1.5"/>
    <rect x="6" y="24" width="10" height="14" rx="1.5" fill="#2d2820" stroke="#4d4030" stroke-width="1"/>
    <rect x="20" y="24" width="16" height="14" rx="1.5" fill="#2d2820" stroke="#4d4030" stroke-width="1"/>
    <rect x="40" y="24" width="10" height="14" rx="1.5" fill="#2d2820" stroke="#4d4030" stroke-width="1"/>
    <rect x="4" y="4" width="48" height="20" rx="2" fill="url(#roof-shelter)"/>
    <rect x="10" y="6" width="10" height="10" rx="2" fill="#60A5FA" opacity=".8"/>
    <rect x="36" y="6" width="10" height="10" rx="2" fill="#60A5FA" opacity=".8"/>
    <path d="M28 0 L28 4" stroke="#fff" stroke-opacity=".2" stroke-width="1.5" stroke-dasharray="3 3"/>
    <circle cx="28" cy="2" r="3" fill="#fff" opacity=".2"/>
  </g>`;
}

function treeSvg(t) {
  const p = P(t.x, t.y, 0);
  const isPine = Math.random() > 0.5;
  if (ui.lite) {
    return `<circle class="tree" cx="${p[0]}" cy="${p[1]}" r="${isPine ? 6 : 8}" fill="#1a4a2a" opacity="0.7"/>`;
  }
  if (isPine) {
    return `<g class="tree" transform="translate(${p[0]},${p[1]})">
      <path d="M0 -18 L-10 -2 L10 -2 Z" fill="#1a3a1a" stroke="#2a4a2a" stroke-width="0.5"/>
      <path d="M0 -14 L-8 2 L8 2 Z" fill="#1e451e" stroke="#2a4a2a" stroke-width="0.5"/>
      <path d="M0 -10 L-6 6 L6 6 Z" fill="#225022" stroke="#2a4a2a" stroke-width="0.5"/>
      <rect x="-2" y="6" width="4" height="6" fill="#3d2a1a"/>
    </g>`;
  } else {
    return `<g class="tree" transform="translate(${p[0]},${p[1]})">
      <ellipse cx="0" cy="4" rx="10" ry="8" fill="#1a401a" opacity="0.8"/>
      <ellipse cx="0" cy="0" rx="9" ry="7" fill="#1e481e" opacity="0.9"/>
      <ellipse cx="-2" cy="-2" rx="7" ry="6" fill="#225022"/>
      <rect x="-1.5" y="8" width="3" height="6" fill="#3d2a1a"/>
    </g>`;
  }
}

function boxSvg(b, lite) {
  const p = P(b.x, b.y, b.h + 4);
  const roofType = b.hospital ? "roof-hosp" : b.com ? "roof-com" : "roof-res";
  const roofPattern = b.com ? "roof-tiles" : "roof-shingles";
  if (lite) {
    return `<g class="bld" transform="translate(${p[0] - b.w/2},${p[1] - b.h - b.d})" data-ent="${b.ent || ''}">
      <rect width="${b.w}" height="${b.h + b.d}" fill="#2a3a4a" stroke="#3a4a5a" stroke-width="1" rx="2"/>
      <rect y="${b.d}" width="${b.w}" height="${b.h}" fill="${b.hospital ? "#4a6a8a" : b.com ? "#3a3a4a" : "#3a3028"}" rx="1"/>
    </g>`;
  }
  const windows = b.com ? 4 : 2;
  let winSvg = "";
  for (let i = 0; i < windows; i++) {
    const wx = (b.w / (windows + 1)) * (i + 1) - 4;
    const wy = b.d + 4;
    winSvg += `<rect x="${wx}" y="${wy}" width="8" height="12" rx="1" fill="#2a3a4a" stroke="#1a2a3a" stroke-width="0.5"/>`;
  }
  return `<g class="bld" transform="translate(${p[0] - b.w/2},${p[1] - b.h - b.d})" filter="url(#softshadow)" data-ent="${b.ent || ''}">
    <rect width="${b.w}" height="${b.d}" fill="#2a2a2a" stroke="#3a3a3a" stroke-width="1"/>
    <rect y="${b.d}" width="${b.w}" height="${b.h}" fill="${b.hospital ? "#3a5a7a" : b.com ? "#3a3a4a" : "#3a3028"}" stroke="${b.hospital ? "#4a6a8a" : b.com ? "#4a4a5a" : "#4a3a2a"}" stroke-width="1" rx="2"/>
    ${winSvg}
    <rect y="${b.d - 2}" width="${b.w}" height="${b.h + 4}" fill="url(#${roofType})" rx="2"/>
    <rect y="${b.d - 2}" width="${b.w}" height="${b.h + 4}" fill="url(#${roofPattern})" rx="2" opacity="0.15"/>
    ${b.hospital ? `<rect x="${b.w/2 - 8}" y="${b.d - 14}" width="16" height="16" rx="2" fill="#c8d8e8" stroke="#fff" stroke-width="1"/>
      <rect x="${b.w/2 - 4}" y="${b.d - 10}" width="8" height="8" fill="#ff4444"/>` : ""}
    ${b.v > 0 ? `<rect x="${b.w/2 - 10}" y="${b.d - 18}" width="20" height="6" rx="2" fill="#091522" stroke="#60A5FA" stroke-width="1"/><text x="${b.w/2}" y="${b.d - 14}" text-anchor="middle" font-size="8" fill="#60A5FA" font-weight="700">+${b.v}</text>` : ""}
  </g>`;
}

function groundSvg(city) {
  if (ui.lite) return `<rect width="1044" height="800" fill="url(#gplate)"/>`;
  return `<rect width="1044" height="800" fill="url(#gplate)"/>
  <g fill="none" stroke="#1a3048" stroke-width="0.5" opacity="0.3">
    ${Array.from({length: 50}, (_, i) => `<line x1="${i * 22}" y1="0" x2="${i * 22}" y2="800"/>`).join("")}
    ${Array.from({length: 38}, (_, i) => `<line x1="0" y1="${i * 22}" x2="1044" y2="${i * 22}"/>`).join("")}
  </g>
  ${city.trees.slice(0, 30).map(t => `<circle cx="${P(t.x, t.y, 0)[0]}" cy="${P(t.x, t.y, 0)[1]}" r="12" fill="#0f2a1a" opacity="0.15"/>`).join("")}
  ${city.trees.slice(30, 60).map(t => `<circle cx="${P(t.x, t.y, 0)[0]}" cy="${P(t.x, t.y, 0)[1]}" r="8" fill="#0f2a1a" opacity="0.1"/>`).join("")}
  ${city.hospitals.map(h => {
    const p = P(h.x, h.y, 0);
    return `<g transform="translate(${p[0] - 30},${p[1] - 40})" filter="url(#softshadow)">
      <rect width="60" height="30" rx="4" fill="#3a5a7a" stroke="#4a7ab8" stroke-width="1.5"/>
      <rect x="5" y="8" width="15" height="18" rx="2" fill="#2a4a6a" stroke="#3a5a7a" stroke-width="0.5"/>
      <rect x="25" y="8" width="15" height="18" rx="2" fill="#2a4a6a" stroke="#3a5a7a" stroke-width="0.5"/>
      <rect x="45" y="8" width="10" height="18" rx="2" fill="#2a4a6a" stroke="#3a5a7a" stroke-width="0.5"/>
      <rect y="-12" width="60" height="18" rx="3" fill="url(#roof-hosp)"/>
      <rect x="26" y="-10" width="8" height="8" rx="1.5" fill="#ff4444"/>
      <rect x="26" y="-22" width="8" height="14" rx="2" fill="#fff" stroke="#ff4444" stroke-width="1"/>
      <text x="30" y="-12" text-anchor="middle" font-size="9" font-weight="700" fill="#ff4444">H</text>
      <text x="30" y="35" text-anchor="middle" font-size="9" fill="#cfe0f3">${esc(h.name)}</text>
    </g>`;
  }).join("")}
  `;
}
