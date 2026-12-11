"""Independent critic. Re-derives every hard constraint from raw evidence; trusts nothing
the planner or the validity engine stored except the plan's own claims, which it checks."""
from __future__ import annotations
from collections import defaultdict
from .model import LOAD_MIN, UNLOAD_MIN

CHECKS = [("C1", "Every decision is linked to existing evidence"),
          ("C2", "Routes are connected walks from the right origin"),
          ("C3", "Only confirmed-open roads are used"),
          ("C4", "Teams are available, within capacity and never double-booked"),
          ("C5", "Shelter free places are never exceeded"),
          ("C6", "No zone receives more people than reported"),
          ("C7", "Timings match the road network")]


def review(plan, world) -> dict:
    sc, net, store = world.s, world.net, world.store
    v = []
    def bad(check, did, text):
        v.append({"check": check, "decision": did, "text": text})
    teams = sc["teams_by_id"]
    by_id = {d.id: d for d in plan.decisions}
    for d in plan.decisions:
        if not d.deps or any(not x.evidence_ids for x in d.deps):
            bad("C1", d.id, f"{d.id} has a dependency with no evidence behind it")
        for x in d.deps:
            for eid in x.evidence_ids:
                if store.get(eid) is None:
                    bad("C1", d.id, f"{d.id} cites unknown evidence {eid}")
        t = teams.get(d.team)
        if t is None:
            bad("C4", d.id, f"Unknown team {d.team}")
            continue
        expect = by_id[d.after].shelter if d.after in by_id else t["base"]
        if d.origin != expect or not d.route or d.route[0] != d.origin or d.zone not in d.route or d.route[-1] != d.shelter:
            bad("C2", d.id, f"{d.id} route does not run origin -> {d.zone} -> {d.shelter}")
        total = net.path_minutes(d.route, d.edges)
        if total is None:
            bad("C2", d.id, f"{d.id} route is not a connected walk")
        else:
            zi = d.route.index(d.zone) if d.zone in d.route else 0
            to_zone = net.path_minutes(d.route[:zi + 1], d.edges[:zi]) or 0
            pick, drop = d.start + to_zone, d.start + total + LOAD_MIN
            if (d.eta_pickup, d.eta_dropoff, d.end) != (pick, drop, drop + UNLOAD_MIN):
                bad("C7", d.id, f"{d.id} timings do not match the network (expected pickup T+{pick}, end T+{drop + UNLOAD_MIN})")
        for e in dict.fromkeys(d.edges):
            r = world.res(f"road:{e}", "status")
            if r.value != "open":
                bad("C3", d.id, f"{d.id} uses road {e}, which is {r.value or 'unknown'}" + (" (disputed)" if r.status == "disputed" else ""))
        if not world.team_available(d.team):
            bad("C4", d.id, f"{d.id} uses team {d.team}, which is unavailable")
        if d.people > t["capacity"]:
            bad("C4", d.id, f"{d.id} carries {d.people} but team {d.team} holds {t['capacity']}")
    for tid in {d.team for d in plan.decisions}:
        seq = sorted((d for d in plan.decisions if d.team == tid), key=lambda x: (x.start, x.id))
        for a, b in zip(seq, seq[1:]):
            if b.start < a.end or b.after != a.id:
                bad("C4", b.id, f"{b.id} overlaps or is not sequenced after {a.id}")
    load = defaultdict(int)
    zone_load = defaultdict(int)
    for d in plan.decisions:
        load[d.shelter] += d.people
        zone_load[d.zone] += d.people
    for sid, n in sorted(load.items()):
        cap = world.free_places(sid)
        if n > cap:
            for d in plan.decisions:
                if d.shelter == sid:
                    bad("C5", d.id, f"{sid} receives {n} people but has {cap} free places")
    for zid, n in sorted(zone_load.items()):
        z = world.zone(zid)
        if z["people"] is None or n > z["people"]:
            for d in plan.decisions:
                if d.zone == zid:
                    bad("C6", d.id, f"{zid} is assigned {n} people but {z['people']} are reported")
    warnings = []
    for d in plan.decisions:
        for x in d.deps:
            r = world.res(x.subject, x.attr)
            if r.status == "stale":
                warnings.append({"decision": d.id, "text": f"{d.id}: evidence for {x.subject} is stale ({r.note})"})
            if x.attr == "people_in_need" and r.status == "unverified":
                warnings.append({"decision": d.id, "text": f"{d.id}: head-count at {x.subject} is unverified"})
    for d in plan.decisions:
        for w in d.warnings:
            if w.startswith("Pickup ETA"):
                warnings.append({"decision": d.id, "text": f"{d.id}: {w}"})
    seen = set()
    warnings = [w for w in warnings if not (w["text"] in seen or seen.add(w["text"]))]
    counts = defaultdict(int)
    for x in v:
        counts[x["check"]] += 1
    checks = [{"id": i, "label": l, "violations": counts[i], "passed": counts[i] == 0} for i, l in CHECKS]
    return {"passed": not v, "violations": v, "warnings": warnings, "checks": checks}
