"""Adaptive planner: priority-ordered, earliest-completion greedy with hard constraints.

Hard constraints: only open (or confirmed) roads; team capacity; shelter free places;
no over-assignment beyond the reported need. `frozen` decisions are kept untouched and their
resource use is subtracted first - that is what makes re-planning minimal.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from .model import Decision, Dep, Plan, Unserved, LOAD_MIN, UNLOAD_MIN, SLA_MIN
from .priority import rank_cases
from .world import World


class IdGen:
    def __init__(self, start=0):
        self.n = start

    def next(self) -> str:
        self.n += 1
        return f"M{self.n}"


def name(world, nid):
    return world.s["nodes"].get(nid, {}).get("name", nid)


def build_deps(world, team, zone, shelter, edges) -> list:
    deps = []
    def add(subject, attr):
        r = world.res(subject, attr)
        deps.append(Dep(subject, attr, r.value, r.status, list(r.evidence_ids)))
    add(f"zone:{zone}", "people_in_need")
    for e in edges:
        add(f"road:{e}", "status")
    add(f"shelter:{shelter}", "free_places")
    add(f"team:{team}", "available")
    return deps


def attach_metadata(decisions: list, world, cases: list) -> None:
    """Refresh tier/rank/deps/tripwires/warnings from the current world (used on plan + replan)."""
    by_zone = {c.zone: c for c in cases}
    for d in decisions:
        c = by_zone.get(d.zone)
        if c:
            d.tier, d.rank = c.tier, c.order
            d.rationale = f"{name(world, d.zone)}: {c.rationale}"
        d.deps = build_deps(world, d.team, d.zone, d.shelter, d.edges)
    cum_s, cum_z = Counter(), Counter()
    for d in sorted(decisions, key=lambda x: (x.rank, x.start, x.id)):
        cum_s[d.shelter] += d.people
        cum_z[d.zone] += d.people
        tw = [f"Road {e} stops being open" for e in dict.fromkeys(d.edges)]
        tw.append(f"{name(world, d.shelter)} free places fall below {cum_s[d.shelter]}")
        tw.append(f"Team {d.team} becomes unavailable")
        tw.append(f"Head-count at {name(world, d.zone)} drops below {cum_z[d.zone]}")
        d.tripwires = tw
        w = []
        if d.eta_pickup > SLA_MIN[d.tier]:
            w.append(f"Pickup ETA T+{d.eta_pickup} min is later than the tier-{d.tier} target of {SLA_MIN[d.tier]} min")
        if any(x.attr == "people_in_need" and x.status == "unverified" for x in d.deps):
            w.append("Head-count rests on a single low-trust source")
        if any(x.status == "stale" for x in d.deps):
            w.append("Relies on stale evidence; re-verify before approving")
        d.warnings = w


def make_plan(world: World, frozen: list, idgen: IdGen, version: int, plan_id: str) -> Plan:
    sc, net = world.s, world.net
    cases, needs_info = rank_cases(world)
    teams = sorted((t for t in sc["teams"] if world.team_available(t["id"])), key=lambda t: t["id"])
    tinfo = {t["id"]: t for t in sc["teams"]}
    shelters = sorted(sc["shelters"])
    state = {t["id"]: (t["base"], 0, None) for t in teams}
    for d in sorted(frozen, key=lambda x: (x.start, x.id)):
        if d.team in state:
            state[d.team] = (d.shelter, d.end, d.id)
    left = {s: world.free_places(s) for s in shelters}
    served = Counter()
    for d in frozen:
        left[d.shelter] -= d.people
        served[d.zone] += d.people
    memo: dict = {}

    def sp(a, b):
        if (a, b) not in memo:
            memo[(a, b)] = net.shortest(a, b, world.road_usable)
        return memo[(a, b)]

    new, unserved = [], []
    for c in cases:
        remaining = c.people - served[c.zone]
        guard = 0
        while remaining > 0 and guard < 60:
            guard += 1
            best = None
            for t in teams:
                pos, tm, _ = state[t["id"]]
                p1 = sp(pos, c.zone)
                if not p1:
                    continue
                for s in shelters:
                    if left[s] <= 0:
                        continue
                    p2 = sp(c.zone, s)
                    if not p2:
                        continue
                    n = min(t["capacity"], remaining, left[s])
                    pickup = tm + p1[0]
                    drop = pickup + LOAD_MIN + p2[0]
                    key = (drop, -n, t["id"], s)
                    if best is None or key < best[0]:
                        best = (key, t, s, p1, p2, n, tm, pickup, drop)
            if best is None:
                unserved.append(diagnose(world, c, remaining, state, left, teams, shelters))
                break
            _, t, s, p1, p2, n, tm, pickup, drop = best
            pos, _, prev_id = state[t["id"]]
            d = Decision(idgen.next(), t["id"], c.zone, s, n, p1[1] + p2[1][1:], p1[2] + p2[2], tm, pickup,
                         drop, drop + UNLOAD_MIN, pos, prev_id, c.tier, c.order, "")
            new.append(d)
            state[t["id"]] = (s, d.end, d.id)
            left[s] -= n
            remaining -= n
            served[c.zone] += n
    for ni in needs_info:
        unserved.append(Unserved(ni["zone"], 0, "NEEDS_INFO", ni["reason"], ni["evidence_ids"]))
    decisions = list(frozen) + new
    attach_metadata(decisions, world, cases)
    return Plan(plan_id, version, decisions, unserved)


def diagnose(world, case, remaining, state, left, teams, shelters) -> Unserved:
    zn = name(world, case.zone)
    disputed = world.disputed_keys()
    dis_ev = sorted({i for k in disputed for i in world.res(*k).evidence_ids})
    if not teams:
        return Unserved(case.zone, remaining, "NO_TEAM", f"No available team can be assigned to {zn}.")
    opt = World(world.s, world.store, world.now, optimistic=True)
    reach = [t for t in teams if world.net.shortest(state[t["id"]][0], case.zone, world.road_usable)]
    if not reach:
        if any(opt.net.shortest(state[t["id"]][0], case.zone, opt.road_usable) for t in teams):
            return Unserved(case.zone, remaining, "NEEDS_VERIFICATION",
                            f"{zn} is reachable only if a disputed road is confirmed open.", dis_ev)
        return Unserved(case.zone, remaining, "NO_ROUTE", f"No usable route from any available team to {zn}.")
    open_sh = [s for s in shelters if left[s] > 0 and world.net.shortest(case.zone, s, world.road_usable)]
    if not open_sh:
        if all(left[s] <= 0 for s in shelters):
            if any(opt.free_places(s) - (world.free_places(s) - left[s]) > 0 for s in shelters):
                return Unserved(case.zone, remaining, "NEEDS_VERIFICATION",
                                "Shelter capacity is disputed; confirming it could free places.", dis_ev)
            return Unserved(case.zone, remaining, "SHELTER_FULL", f"No shelter has free places for people from {zn}.")
        if any(opt.net.shortest(case.zone, s, opt.road_usable) for s in shelters if left[s] > 0):
            return Unserved(case.zone, remaining, "NEEDS_VERIFICATION",
                            f"Shelters are reachable from {zn} only via a disputed road.", dis_ev)
        return Unserved(case.zone, remaining, "NO_ROUTE_TO_SHELTER", f"No usable route from {zn} to any shelter with free places.")
    return Unserved(case.zone, remaining, "NO_TEAM", f"Team capacity exhausted for {zn}.")
