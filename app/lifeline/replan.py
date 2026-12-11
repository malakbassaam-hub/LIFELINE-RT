"""Minimal re-planning, priority insertion and plan comparison."""
from __future__ import annotations
import copy
from .model import LOAD_MIN, UNLOAD_MIN, Plan, SLA_MIN
from .planner import make_plan, IdGen

KEEP = {"unchanged", "still_valid", "retime", "stale_risk"}
PREEMPT_MIN_GAIN = 15      # minutes of SLA overrun that must be saved before lower-priority work is rescheduled


def retime(survivors: list, world) -> tuple[list, list]:
    """Re-sequence each team's surviving missions (re-routing when the origin changed)."""
    net, kept, dropped = world.net, [], []
    for tid in sorted({d.team for d in survivors}):
        pos, t, prev = world.s["teams_by_id"][tid]["base"], 0, None
        for d in sorted((x for x in survivors if x.team == tid), key=lambda x: (x.start, x.id)):
            if not (d.origin == pos and all(world.road_usable(e) for e in d.edges)):
                p1 = net.shortest(pos, d.zone, world.road_usable)
                p2 = net.shortest(d.zone, d.shelter, world.road_usable)
                if not p1 or not p2:
                    dropped.append((d, "No usable route after the team sequence changed"))
                    continue
                d.route, d.edges, d.origin = p1[1] + p2[1][1:], p1[2] + p2[2], pos
                to_zone, total = p1[0], p1[0] + p2[0]
            else:
                zi = d.route.index(d.zone)
                to_zone = net.path_minutes(d.route[:zi + 1], d.edges[:zi])
                total = net.path_minutes(d.route, d.edges)
            d.start, d.eta_pickup = t, t + to_zone
            d.eta_dropoff = t + total + LOAD_MIN
            d.end = d.eta_dropoff + UNLOAD_MIN
            d.after = prev
            pos, t, prev = d.shelter, d.end, d.id
            kept.append(d)
    return kept, dropped


def sla_overrun(plan: Plan, max_tier: int) -> int:
    return sum(max(0, d.eta_pickup - SLA_MIN[d.tier]) for d in plan.decisions if d.tier <= max_tier)


def replan(old: Plan, impact: dict, world, idgen: IdGen, version: int, plan_id: str, preempt: bool = True):
    """Keep every surviving decision (re-timed if needed) and plan only uncovered demand.
    Priority insertion: if a NEW case outranks work that is merely queued, and rescheduling that
    lower-priority work cuts the new case's SLA overrun by >= PREEMPT_MIN_GAIN minutes, do it and say so."""
    survivors = [copy.deepcopy(d) for d in old.decisions if impact["decisions"][d.id]["status"] in KEEP]
    kept, dropped = retime(copy.deepcopy(survivors), world)
    gen_a = IdGen(idgen.n)
    plan = make_plan(world, kept, gen_a, version, plan_id)
    chosen_gen, preempted = gen_a, []
    old_ids = {d.id for d in old.decisions}
    new_tiers = [d.tier for d in plan.decisions if d.id not in old_ids]
    if preempt and new_tiers:
        top = min(new_tiers)
        release = [d for d in survivors if d.tier > top]
        if release:
            keep2, dropped2 = retime(copy.deepcopy([d for d in survivors if d.tier <= top]), world)
            gen_b = IdGen(idgen.n)
            alt = make_plan(world, keep2, gen_b, version, plan_id)
            if sla_overrun(plan, top) - sla_overrun(alt, top) >= PREEMPT_MIN_GAIN:
                plan, chosen_gen, kept, dropped = alt, gen_b, keep2, dropped2
                preempted = [d.id for d in release]
                for d in release:
                    dropped.append((d, f"Rescheduled behind a higher-priority (tier {top}) case"))
    idgen.n = chosen_gen.n
    diff = diff_plans(old, plan, impact, world, dropped, preempted)
    return plan, diff


def diff_plans(old: Plan, new: Plan, impact: dict, world, dropped=(), preempted=()) -> dict:
    o, n = {d.id: d for d in old.decisions}, {d.id: d for d in new.decisions}
    dropped_reason = {d.id: r for d, r in dropped}
    pre = set(preempted)
    kept, removed, added = [], [], []
    for i, d in o.items():
        if i in n:
            nd = n[i]
            moved = (nd.start, nd.end, nd.route) != (d.start, d.end, d.route)
            kept.append({"id": i, "retimed": moved, "rerouted": nd.route != d.route, "shift": nd.end - d.end,
                         "old_end": d.end, "new_end": nd.end, "status": impact["decisions"][i]["status"]})
        else:
            reasons = impact["decisions"][i]["reasons"] or [{"text": dropped_reason.get(i, "Removed"), "evidence_ids": []}]
            removed.append({"id": i, "zone": d.zone, "team": d.team, "shelter": d.shelter, "people": d.people,
                            "reasons": reasons, "status": impact["decisions"][i]["status"], "preempted": i in pre})
    for i, d in n.items():
        if i not in o:
            rep = [r["id"] for r in removed if r["zone"] == d.zone]
            added.append({"id": i, "replaces": rep, "zone": d.zone, "team": d.team, "shelter": d.shelter, "people": d.people})
    def served(p): return sum(d.people for d in p.decisions)
    def shelter_load(p):
        out = {}
        for d in p.decisions:
            out[d.shelter] = out.get(d.shelter, 0) + d.people
        return out
    unchanged_ids = [i for i, x in impact["decisions"].items() if x["status"] == "unchanged" and i not in pre]
    return {"kept": kept, "removed": removed, "added": added,
            "served_before": served(old), "served_after": served(new),
            "shelter_before": shelter_load(old), "shelter_after": shelter_load(new),
            "unchanged_total": len(unchanged_ids), "unchanged_preserved": sum(1 for i in unchanged_ids if i in n),
            "preempted": len(pre),
            "preserved_ratio": round(len(kept) / len(o), 3) if o else 1.0,
            "old_version": old.version, "new_version": new.version}
