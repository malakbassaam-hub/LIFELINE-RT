"""Adaptive Decision Validity Engine.

Every decision stores a snapshot of the evidence it relied on (Dep). `assess` compares that
snapshot with the current resolved world, re-checks ONLY decisions whose dependencies changed,
then propagates through shared resources (shelter capacity, team sequence, zone demand).

Statuses (highest precedence first):
  invalid             a hard constraint is broken by confirmed evidence
  blocked_unverified  relies on evidence that is now disputed (treated as unusable until verified)
  retime              still valid, but an earlier mission in the same team sequence was removed
  stale_risk          relies on evidence that has gone stale; re-verify
  still_valid         a dependency changed but the constraint still holds
  unchanged           no dependency changed
"""
from __future__ import annotations
from collections import defaultdict

LEVEL = {"unchanged": 0, "still_valid": 1, "stale_risk": 2, "retime": 3, "blocked_unverified": 4, "invalid": 5}
BAD = {"invalid", "blocked_unverified"}


def _cls(status: str) -> str:
    return "ok" if status in ("verified", "unverified") else status


def label(world, subject: str) -> str:
    kind, _, ident = subject.partition(":")
    if kind == "road":
        return f"Road {ident} ({world.s['edges'][ident].get('name', '')})".replace(" ()", "")
    if kind == "team":
        return f"Team {world.s['teams_by_id'][ident]['name']}"
    return world.s["nodes"].get(ident, {}).get("name", ident)


def assess(plan, world) -> dict:
    decs = {d.id: d for d in plan.decisions}
    st = {i: ["unchanged", []] for i in decs}

    def mark(did, level, code, text, ev, subject="", attr=""):
        if LEVEL[level] > LEVEL[st[did][0]]:
            st[did][0] = level
        if any(r["text"] == text for r in st[did][1]):
            return
        st[did][1].append({"code": code, "text": text, "evidence_ids": list(ev), "subject": subject, "attr": attr})

    changes: dict = {}
    touched = defaultdict(list)
    for d in plan.decisions:
        for dep in d.deps:
            cur = world.res(dep.subject, dep.attr)
            if dep.value != cur.value or _cls(dep.status) != _cls(cur.status):
                touched[d.id].append((dep, cur))
                k = (dep.subject, dep.attr)
                ch = changes.setdefault(k, {"subject": dep.subject, "attr": dep.attr, "label": label(world, dep.subject),
                                            "before": dep.value, "before_status": dep.status, "after": cur.value,
                                            "after_status": cur.status, "evidence_ids": list(cur.evidence_ids),
                                            "note": cur.note, "affected": []})
                ch["affected"].append(d.id)
    shelter_changed = set()
    for did, pairs in touched.items():
        for dep, cur in pairs:
            kind = dep.subject.split(":")[0]
            lab = label(world, dep.subject)
            if kind == "road":
                if cur.value != "open":
                    if cur.status == "disputed":
                        mark(did, "blocked_unverified", "ROAD_DISPUTED", f"{lab} is disputed ({cur.note}); treated as unusable until verified", cur.evidence_ids, dep.subject, dep.attr)
                    else:
                        mark(did, "invalid", "ROAD_CLOSED", f"{lab} is now {cur.value}", cur.evidence_ids, dep.subject, dep.attr)
                elif cur.status == "stale":
                    mark(did, "stale_risk", "STALE", f"Evidence for {lab} is stale ({cur.note})", cur.evidence_ids, dep.subject, dep.attr)
                else:
                    mark(did, "still_valid", "DEP_CHANGED", f"{lab} evidence changed but the road is still open", cur.evidence_ids, dep.subject, dep.attr)
            elif kind == "team":
                if not cur.value:
                    lvl = "blocked_unverified" if cur.status == "disputed" else "invalid"
                    mark(did, lvl, "TEAM_DOWN", f"{lab} is unavailable" + (f" ({cur.note})" if cur.status == "disputed" else " (reported out of service)"), cur.evidence_ids, dep.subject, dep.attr)
                elif cur.status == "stale":
                    mark(did, "stale_risk", "STALE", f"Evidence for {lab} is stale", cur.evidence_ids, dep.subject, dep.attr)
            elif kind == "zone":
                if cur.status == "stale":
                    mark(did, "stale_risk", "STALE", f"Head-count evidence for {lab} is stale ({cur.note})", cur.evidence_ids, dep.subject, dep.attr)
            elif kind == "shelter":
                shelter_changed.add(dep.subject.split(":")[1])
                if cur.status == "stale":
                    mark(did, "stale_risk", "STALE", f"Evidence for {lab} is stale", cur.evidence_ids, dep.subject, dep.attr)
    # shelter capacity: keep missions in priority order while cumulative people fit
    for sid in sorted(shelter_changed):
        r = world.res(f"shelter:{sid}", "free_places")
        cap, cum = world.free_places(sid), 0
        cand = sorted((d for d in plan.decisions if d.shelter == sid and st[d.id][0] not in BAD),
                      key=lambda x: (x.rank, x.start, x.id))
        for d in cand:
            cum += d.people
            sn = label(world, f"shelter:{sid}")
            if cum > cap:
                lvl = "blocked_unverified" if r.status == "disputed" else "invalid"
                mark(d.id, lvl, "SHELTER_CAPACITY", f"{sn} now has {cap} free places; commitments in priority order reach {cum}", r.evidence_ids, f"shelter:{sid}", "free_places")
            else:
                mark(d.id, "still_valid", "CAPACITY_OK", f"{sn} free places changed to {cap}; this mission still fits (cumulative {cum})", r.evidence_ids, f"shelter:{sid}", "free_places")
    # zone demand
    demand, unserved_map = [], {u.zone: u.people for u in plan.unserved}
    zones = set(world.s["zones"])
    for zid in sorted(zones):
        z = world.zone(zid)
        mine = sorted((d for d in plan.decisions if d.zone == zid and st[d.id][0] not in BAD),
                      key=lambda x: (x.start, x.id))
        if z["people"] is None:
            continue
        need, covered = z["people"], sum(d.people for d in mine)
        for d in reversed(mine):
            if covered > need:
                mark(d.id, "invalid", "DEMAND_REDUCED", f"Head-count at {label(world, zid)} is now {need}; this mission is no longer needed", z["people_res"].evidence_ids, f"zone:{zid}", "people_in_need")
                covered -= d.people
        if need > 0 or covered > 0:
            demand.append({"zone": zid, "need": need, "covered": covered, "uncovered": max(0, need - covered)})
    # team sequence propagation
    for tid in sorted({d.team for d in plan.decisions}):
        seq = sorted((d for d in plan.decisions if d.team == tid), key=lambda x: (x.start, x.id))
        broken = None
        for d in seq:
            if st[d.id][0] in BAD:
                broken = broken or d
            elif broken is not None:
                mark(d.id, "retime", "SEQUENCE", f"Earlier mission {broken.id} of team {label(world, 'team:' + tid)} is no longer valid; this mission's start shifts", [], f"team:{tid}", "available")
    for ch in changes.values():
        ch["affected"] = sorted(set(ch["affected"]), key=lambda x: int(x[1:]))
    counts = defaultdict(int)
    for lvl, _ in st.values():
        counts[lvl] += 1
    people_risk = sum(decs[i].people for i, (lvl, _) in st.items() if lvl in BAD)
    new_uncovered = [x for x in demand if x["uncovered"] != unserved_map.get(x["zone"], 0)]
    needs = bool(counts["invalid"] or counts["blocked_unverified"] or counts["retime"] or new_uncovered)
    return {"decisions": {i: {"status": s, "reasons": r} for i, (s, r) in st.items()},
            "changes": sorted(changes.values(), key=lambda c: c["subject"]),
            "demand": demand, "counts": dict(counts), "people_at_risk": people_risk,
            "needs_replan": needs, "uncovered": new_uncovered}
