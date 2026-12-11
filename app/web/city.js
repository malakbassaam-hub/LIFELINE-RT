"use strict";
/* Procedural 2.5D (isometric) city. Roads, zones, shelters, depots and routes come from engine data;
   buildings, trees, parks and the two hospitals are illustrative scenery generated from a fixed seed. */
const ISO = { sx: 0.6, sy: 0.44, ox: 414, oy: 40 };
const P = (x, y, z = 0) => [ISO.ox + (x - y) * ISO.sx, ISO.oy + (x + y) * ISO.sy - z];
const pts = a => a.map(p => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" ");
function hash(i, j, s = 1) { let h = (i * 374761393 + j * 668265263 + s * 2147483647) | 0; h = (h ^ (h >>> 13)) * 1274126177 | 0; return ((h ^ (h >>> 16)) >>> 0) / 4294967295; }
function dSeg(px, py, ax, ay, bx, by) { const dx = bx - ax, dy = by - ay, l = dx * dx + dy * dy || 1; let t = ((px - ax) * dx + (py - ay) * dy) / l; t = Math.max(0, Math.min(1, t)); return Math.hypot(px - (ax + t * dx), py - (ay + t * dy)); }
function dPoly(px, py, poly) { let m = 1e9; for (let i = 0; i < poly.length - 1; i++) m = Math.min(m, dSeg(px, py, poly[i][0], poly[i][1], poly[i + 1][0], poly[i + 1][1])); return m; }
const PAL = {
  res: [["#c9b9a6", "#9b8b79", "#7a6c5d"], ["#b7c2cf", "#8b97a6", "#6c7786"], ["#d1c2a0", "#a39574", "#80745a"]],
  com: [["#7fb4e8", "#4f86bd", "#3a6794"], ["#8fc6d9", "#5a95aa", "#44768a"], ["#9aa9e6", "#6877b8", "#515f96"]],
  roofs: ["#6b5a4d", "#5c6773", "#7d4f48"] };

function buildCity(geo, lite) {
  const nodes = {}; geo.nodes.forEach(n => nodes[n.id] = n);
  const roads = geo.roads.map(r => ({ id: r.id, a: nodes[r.a], b: nodes[r.b] }));
  const river = geo.river, bldgs = [], trees = [], taken = [];
  const keyN = geo.nodes.filter(n => n.type !== "junction");
  const near = (x, y) => { let m = 1e9; roads.forEach(r => m = Math.min(m, dSeg(x, y, r.a.x, r.a.y, r.b.x, r.b.y))); return m; };
  const comC = [nodes.J1, nodes.J2].filter(Boolean);
  for (let gx = 0; gx < 23; gx++) for (let gy = 0; gy < 15; gy++) {
    const x = 34 + gx * 42 + (hash(gx, gy, 3) - .5) * 14, y = 30 + gy * 42 + (hash(gx, gy, 4) - .5) * 14;
    if (x < 14 || x > 986 || y < 14 || y > 626) continue;
    const dr = near(x, y), dv = dPoly(x, y, river);
    let dn = 1e9, dz = 1e9; keyN.forEach(n => { const d = Math.hypot(x - n.x, y - n.y); dn = Math.min(dn, d); if (n.type === "zone") dz = Math.min(dz, d); });
    if (dr < 22 || dv < 40 || dn < 52) continue;
    const r = hash(gx, gy, 5), dc = Math.min(...comC.map(n => Math.hypot(x - n.x, y - n.y)));
    if (dv < 78 || dr < 34) { if (!lite && r < .55) trees.push({ x, y, s: .7 + hash(gx, gy, 6) * .7 }); continue; }
    const dens = dz < 150 ? .66 : dc < 130 ? .55 : .36;
    if (r < dens) {
      const com = dc < 130 && hash(gx, gy, 7) < .75;
      const w = 18 + hash(gx, gy, 8) * 14, d = 18 + hash(gx, gy, 9) * 12, h = com ? 22 + hash(gx, gy, 10) * 40 : 9 + hash(gx, gy, 10) * 20;
      bldgs.push({ x, y, w, d, h, com, v: Math.floor(hash(gx, gy, 11) * 3), roof: Math.floor(hash(gx, gy, 12) * 3) });
    } else if (!lite && r < dens + .3) trees.push({ x, y, s: .8 + hash(gx, gy, 13) * .6 });
  }
  const hosp = [[470, 240], [640, 470]].map(([tx, ty]) => {
    let best = null, bd = 1e9; bldgs.forEach(b => { const d = Math.hypot(b.x - tx, b.y - ty); if (d < bd) { bd = d; best = b; } });
    if (best) { best.hospital = true; best.w = 38; best.d = 30; best.h = 36; best.com = true; } return best; }).filter(Boolean);
  // bridges: part of a road segment that is over the river band
  const bridges = roads.map(r => { let t0 = null, t1 = null; for (let i = 0; i <= 40; i++) { const t = i / 40, x = r.a.x + (r.b.x - r.a.x) * t, y = r.a.y + (r.b.y - r.a.y) * t; if (dPoly(x, y, river) < 30) { if (t0 === null) t0 = t; t1 = t; } } return t0 === null ? null : { id: r.id, t0, t1 }; }).filter(Boolean);
  bldgs.sort((a, b) => a.x + a.y - (b.x + b.y)); trees.sort((a, b) => a.x + a.y - (b.x + b.y));
  return { nodes, roads, river, bldgs, trees, bridges, hosp };
}
function boxSvg(b, lite) {
  const x0 = b.x - b.w / 2, x1 = b.x + b.w / 2, y0 = b.y - b.d / 2, y1 = b.y + b.d / 2, c = (b.com ? PAL.com : PAL.res)[b.v];
  const top = [P(x0, y0, b.h), P(x1, y0, b.h), P(x1, y1, b.h), P(x0, y1, b.h)], left = [P(x0, y1, 0), P(x1, y1, 0), P(x1, y1, b.h), P(x0, y1, b.h)], right = [P(x1, y0, 0), P(x1, y1, 0), P(x1, y1, b.h), P(x1, y0, b.h)];
  let s = "";
  if (!lite) s += `<polygon points="${pts([P(x0 + b.h * .5, y0 + b.h * .12, 0), P(x1 + b.h * .5, y0 + b.h * .12, 0), P(x1 + b.h * .5, y1 + b.h * .12, 0), P(x0 + b.h * .5, y1 + b.h * .12, 0)])}" fill="#000" opacity=".22"/>`;
  s += `<polygon points="${pts(left)}" fill="${b.hospital ? "#dfe8f0" : c[1]}"/><polygon points="${pts(right)}" fill="${b.hospital ? "#b9c6d3" : c[2]}"/><polygon points="${pts(top)}" fill="${b.hospital ? "#f3f7ff" : b.com ? c[0] : PAL.roofs[b.roof]}"/>`;
  if (!lite && b.h > 26) { const m = b.h * .55; s += `<polyline points="${pts([P(x0, y1, m), P(x1, y1, m)])}" stroke="#fff" stroke-opacity=".18" stroke-width="2"/><polyline points="${pts([P(x1, y0, m), P(x1, y1, m)])}" stroke="#fff" stroke-opacity=".10" stroke-width="2"/>`; }
  if (b.hospital) { const [cx, cy] = P(b.x, b.y, b.h); s += `<path d="M${cx - 3},${cy - 8}h6v5h5v6h-5v5h-6v-5h-5v-6h5z" fill="#ff5263" transform="scale(1)"/>`; }
  return s;
}
function treeSvg(t) { const [x, y] = P(t.x, t.y, 0), s = t.s; return `<ellipse cx="${x}" cy="${y + 2}" rx="${7 * s}" ry="${3 * s}" fill="#000" opacity=".22"/><polygon points="${x},${y - 20 * s} ${x - 7 * s},${y} ${x + 7 * s},${y}" fill="#2f7d5b"/><polygon points="${x},${y - 28 * s} ${x - 5.5 * s},${y - 11 * s} ${x + 5.5 * s},${y - 11 * s}" fill="#3a9a70"/>`; }
function groundSvg(city) {
  const c = [P(0, 0), P(1000, 0), P(1000, 640), P(0, 640)], th = 16;
  const side = [c[3], c[2], [c[2][0], c[2][1] + th], [c[3][0], c[3][1] + th]], side2 = [c[2], c[1], [c[1][0], c[1][1] + th], [c[2][0], c[2][1] + th]];
  let g = `<polygon points="${pts(side)}" fill="#0d2238"/><polygon points="${pts(side2)}" fill="#0a1a2c"/><polygon points="${pts(c)}" fill="url(#gplate)" stroke="#2b4a6b" stroke-width="1.5"/>`;
  for (let i = 1; i < 10; i++) g += `<polyline points="${pts([P(i * 100, 0), P(i * 100, 640)])}" stroke="#4a7aa8" stroke-opacity=".10"/>`;
  for (let j = 1; j < 7; j++) g += `<polyline points="${pts([P(0, j * 100), P(1000, j * 100)])}" stroke="#4a7aa8" stroke-opacity=".10"/>`;
  const L = city.river.map(p => ({ x: p[0], y: p[1] })), band = (w) => { const up = [], dn = []; L.forEach((p, i) => { const q = L[Math.min(L.length - 1, i + 1)], o = L[Math.max(0, i - 1)], dx = q.x - o.x, dy = q.y - o.y, l = Math.hypot(dx, dy) || 1, nx = -dy / l, ny = dx / l; up.push(P(p.x + nx * w, p.y + ny * w)); dn.push(P(p.x - nx * w, p.y - ny * w)); }); return up.concat(dn.reverse()); };
  g += `<polygon points="${pts(band(40))}" fill="#6b8f6a" opacity=".16"/><polygon points="${pts(band(30))}" fill="url(#water)" stroke="#60A5FA" stroke-opacity=".35"/>`;
  [-10, 0, 10].forEach((o, k) => g += `<polyline class="shimmer" style="animation-delay:${k * .7}s" points="${pts(city.river.map(p => P(p[0], p[1] + o)))}" fill="none" stroke="#bfe0ff" stroke-opacity=".32" stroke-width="1.6" stroke-dasharray="14 26"/>`);
  return g;
}
