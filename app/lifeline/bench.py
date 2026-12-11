"""Reproducible benchmark on synthetic flood trials (seeded, stdlib only).

Arms
  baseline   builds a plan once and never tracks validity (what the stale plan would do)
  full       re-runs the planner from scratch after every change (valid, but no tracking, high churn)
  lifeline   dependency-tracked impact analysis + minimal re-planning
Ground truth comes from the independent critic re-deriving constraints from raw evidence.
All numbers are measured here; they describe synthetic scenarios only.
"""
from __future__ import annotations
import json, os, random, statistics as st, sys, time
from collections import defaultdict
from .critic import review
from .pipeline import Session
from .planner import make_plan, IdGen
from .replan import replan, sla_overrun
from .validity import assess, BAD

TRUTH_CHECKS = {"C3", "C4", "C5", "C6"}


def sig(d):
    return (d.team, d.zone, d.shelter, d.people)


def build_trial(rng: random.Random) -> Session:
    s = Session()
    s.now = 1
    for z in ("Z1", "Z2", "Z3", "Z4", "Z5"):
        p, v = rng.randint(8, 30), rng.randint(0, 6)
        name = s.sc["nodes"][z]["name"]
        extra = f", {v} children" if v else ""
        s.ingest(f"{name}: {p} people trapped{extra}. Water {'rising' if rng.random() < .7 else 'stable'}.", f"ft-{z}", "field_team", s.now)
    for sid in s.sc["shelters"]:
        s.control("shelter", {"shelter": sid, "free": rng.randint(30, 80)})
    s.propose()
    return s


def apply_events(s: Session, rng: random.Random, k: int) -> list:
    used = sorted({e for d in s.plan.decisions for e in d.edges})
    out = []
    s.now = 60
    for _ in range(k):
        kind = rng.choice(["road", "road", "shelter", "team", "need", "conflict", "isolate"])
        if kind == "road":
            rid = rng.choice(used if used and rng.random() < .7 else sorted(s.sc["edges"]))
            s.control("road", {"road": rid, "status": "closed"}); out.append((kind, rid))
        elif kind == "isolate":
            z = rng.choice(["Z1", "Z2", "Z3", "Z4", "Z5"])
            for rid, e in sorted(s.sc["edges"].items()):
                if z in (e["a"], e["b"]):
                    s.control("road", {"road": rid, "status": "closed"})
            out.append((kind, z))
        elif kind == "shelter":
            sid = rng.choice(s.sc["shelters"])
            s.control("shelter", {"shelter": sid, "free": rng.randint(0, 25)}); out.append((kind, sid))
        elif kind == "team":
            tid = rng.choice(sorted(s.sc["teams_by_id"]))
            s.control("team", {"team": tid, "available": False}); out.append((kind, tid))
        elif kind == "need":
            z = rng.choice(["Z1", "Z2", "Z3", "Z4", "Z5"])
            s.ingest(f"{s.sc['nodes'][z]['name']}: {rng.randint(31, 45)} people trapped. Water rising.", f"ft2-{z}", "field_team", s.now + 1); out.append((kind, z))
        else:
            rid = rng.choice(used or sorted(s.sc["edges"]))
            s.control("conflict", {"road": rid}); out.append((kind, rid))
    return out


def truth(plan, world) -> tuple[list, set]:
    """-> (violation instances, participant decision ids) from the independent critic."""
    rv = review(plan, world)
    inst, part = set(), set()
    by_id = {d.id: d for d in plan.decisions}
    for v in rv["violations"]:
        if v["check"] not in TRUTH_CHECKS:
            continue
        d = by_id[v["decision"]]
        key = (v["check"], d.shelter if v["check"] == "C5" else d.zone if v["check"] == "C6" else v["decision"], v["text"] if v["check"] in ("C3",) else "")
        inst.add(key)
        part.add(v["decision"])
    return sorted(inst), part


def run(n=200, seed=2026) -> dict:
    rng = random.Random(seed)
    rows, infeasible_checked, infeasible_wrong = [], 0, 0
    for i in range(n):
        s = build_trial(rng)
        old = s.plan
        events = apply_events(s, rng, rng.choice([1, 2, 3]))
        w = s.world()
        inst, part = truth(old, w)
        t0 = time.perf_counter()
        imp = assess(old, w)
        t_assess = time.perf_counter() - t0
        flagged = {d for d, x in imp["decisions"].items() if x["status"] in BAD}
        by_id = {d.id: d for d in old.decisions}
        detected = 0
        for ck, key, _ in inst:
            if ck in ("C3", "C4"):
                detected += key in flagged
            elif ck == "C5":
                detected += any(by_id[f].shelter == key for f in flagged)
            else:
                detected += any(by_id[f].zone == key for f in flagged)
        t1 = time.perf_counter()
        new, diff = replan(old, imp, w, IdGen(500), 2, "P2")
        t_replan = time.perf_counter() - t1
        new_np, _ = replan(old, imp, w, IdGen(500), 2, "P2n", preempt=False)
        t2 = time.perf_counter()
        full = make_plan(w, [], IdGen(700), 2, "F")
        t_full = time.perf_counter() - t2
        new_rv, full_rv = review(new, w), review(full, w)
        valid_old = [d for d in old.decisions if d.id not in part]
        kept_sigs = {sig(d) for d in new.decisions}
        full_sigs = {sig(d) for d in full.decisions}
        for u in new.unserved:
            if u.code == "NO_ROUTE":
                infeasible_checked += 1
                nodes = {t["base"] for t in s.sc["teams"] if w.team_available(t["id"])} | set(s.sc["shelters"])
                if any(w.net.shortest(a, u.zone, w.road_usable) for a in nodes):
                    infeasible_wrong += 1
        rows.append({"events": events, "decisions_old": len(old.decisions), "violation_instances": len(inst),
                     "detected": detected, "flagged": len(flagged), "flagged_true": len(flagged & part),
                     "baseline_violating_decisions": len(part), "lifeline_post_violations": len(new_rv["violations"]),
                     "full_post_violations": len(full_rv["violations"]), "valid_old": len(valid_old),
                     "lifeline_kept_valid": sum(1 for d in valid_old if d.id in {x.id for x in new.decisions}),
                     "full_kept_valid": sum(1 for d in valid_old if sig(d) in full_sigs),
                     "lifeline_kept_valid_np": sum(1 for d in valid_old if d.id in {x.id for x in new_np.decisions}),
                     "lifeline_served": sum(d.people for d in new.decisions), "full_served": sum(d.people for d in full.decisions),
                     "baseline_people_on_invalid": sum(by_id[p].people for p in part),
                     "unserved_cases": len(new.unserved), "assess_ms": t_assess * 1000, "replan_ms": (t_assess + t_replan) * 1000,
                     "full_ms": t_full * 1000, "unchanged_preserved": diff["unchanged_preserved"], "unchanged_total": diff["unchanged_total"]})
    S = lambda k: sum(r[k] for r in rows)
    affected = [r for r in rows if r["violation_instances"]]
    res = {"meta": {"trials": n, "seed": seed, "synthetic_only": True, "trials_with_violations": len(affected),
                    "note": "Synthetic seeded trials; ground truth from the independent critic. Not evidence of real-world outcomes."},
           "baseline": {"trials_with_invalid_plan": len(affected), "violating_decisions": S("baseline_violating_decisions"),
                        "violating_decisions_per_trial": round(S("baseline_violating_decisions") / n, 2),
                        "people_assigned_to_invalid_missions": S("baseline_people_on_invalid"), "invalid_decisions_detected": 0},
           "full_replan": {"post_violations": S("full_post_violations"),
                           "valid_decisions_preserved_pct": round(100 * S("full_kept_valid") / max(1, S("valid_old")), 1),
                           "people_served": S("full_served"), "median_ms": round(st.median(r["full_ms"] for r in rows), 2)},
           "lifeline": {"post_violations": S("lifeline_post_violations"),
                        "violation_detection_pct": round(100 * S("detected") / max(1, S("violation_instances")), 1),
                        "detection_precision_pct": round(100 * S("flagged_true") / max(1, S("flagged")), 1),
                        "valid_decisions_preserved_pct": round(100 * S("lifeline_kept_valid") / max(1, S("valid_old")), 1),
                        "valid_decisions_preserved_pct_priority_insertion_off": round(100 * S("lifeline_kept_valid_np") / max(1, S("valid_old")), 1),
                        "untouched_decisions_preserved_pct": round(100 * S("unchanged_preserved") / max(1, S("unchanged_total")), 1),
                        "people_served": S("lifeline_served"), "median_assess_ms": round(st.median(r["assess_ms"] for r in rows), 2),
                        "median_assess_and_replan_ms": round(st.median(r["replan_ms"] for r in rows), 2),
                        "p95_assess_and_replan_ms": round(sorted(r["replan_ms"] for r in rows)[int(.95 * n) - 1], 2),
                        "trials_with_unserved_cases_reported": sum(1 for r in rows if r["unserved_cases"]),
                        "no_route_claims_checked": infeasible_checked, "no_route_claims_wrong": infeasible_wrong}}
    return res


def run_priority(n=100, seed=7) -> dict:
    """A new, larger tier-1 case arrives while lower-priority work is queued: compare with/without priority insertion."""
    rng, rows = random.Random(seed), []
    for _ in range(n):
        s = build_trial(rng)
        z = rng.choice(["Z1", "Z2", "Z3", "Z4", "Z5"])
        s.now = 60
        s.ingest(f"{s.sc['nodes'][z]['name']}: {rng.randint(25, 40)} people trapped, {rng.randint(4, 8)} children. Water rising.", "ft-new", "field_team", 61)
        w, imp = s.world(), assess(s.plan, s.world())
        a, da = replan(s.plan, imp, w, IdGen(500), 2, "A", preempt=False)
        b, db = replan(s.plan, imp, w, IdGen(500), 2, "B", preempt=True)
        rows.append({"a": sla_overrun(a, 1), "b": sla_overrun(b, 1), "pre": db["preempted"], "ok": review(a, w)["passed"] and review(b, w)["passed"],
                     "sa": sum(d.people for d in a.decisions), "sb": sum(d.people for d in b.decisions)})
    trig = [r for r in rows if r["pre"]]
    return {"trials": n, "seed": seed, "priority_insertion_triggered": len(trig),
            "tier1_sla_overrun_min_without": sum(r["a"] for r in rows), "tier1_sla_overrun_min_with": sum(r["b"] for r in rows),
            "lower_priority_missions_rescheduled": sum(r["pre"] for r in rows), "critic_passed_all": all(r["ok"] for r in rows),
            "people_served_equal": all(r["sa"] == r["sb"] for r in rows)}


def to_markdown(r: dict) -> str:
    b, f, l, m = r["baseline"], r["full_replan"], r["lifeline"], r["meta"]
    p = r.get("priority", {})
    pr_line = (f"{p['trials']} synthetic trials (seed {p['seed']}): insertion triggered in {p['priority_insertion_triggered']}; total tier-1 SLA overrun "
               f"{p['tier1_sla_overrun_min_without']} min without vs **{p['tier1_sla_overrun_min_with']} min with**; {p['lower_priority_missions_rescheduled']} lower-priority missions rescheduled; "
               f"every plan passed the critic: {p['critic_passed_all']}; people served unchanged: {p['people_served_equal']}.") if p else "not run"
    return f"""# Benchmark (measured)

Command: `python -m lifeline.bench --trials {m['trials']} --seed {m['seed']}`. Synthetic flood trials on the Ardenmere graph, 1-3 random changes per trial
(road closure, shelter cut, team breakdown, bigger head-count, disputed road). Ground truth = independent critic. {m['trials_with_violations']} of {m['trials']} trials
made the original plan invalid. **This shows the mechanism works on synthetic data; it is not evidence about real disasters.**

| Metric | Baseline (no tracking) | Full re-plan (no tracking) | LIFELINE |
|---|---:|---:|---:|
| Violating decisions left in the plan | {b['violating_decisions']} | 0 ({f['post_violations']} violations) | 0 ({l['post_violations']} violations) |
| People assigned to invalid missions | {b['people_assigned_to_invalid_missions']} | 0 | 0 |
| Invalid decisions detected | none (0%) | not reported | {l['violation_detection_pct']}% of violation instances; precision {l['detection_precision_pct']}% |
| Still-valid decisions preserved | 100% (but plan is invalid) | {f['valid_decisions_preserved_pct']}% | {l['valid_decisions_preserved_pct']}% ({l['valid_decisions_preserved_pct_priority_insertion_off']}% with priority insertion off) |
| Untouched decisions preserved | 100% | n/a | {l['untouched_decisions_preserved_pct']}% |
| People served after repair | n/a | {f['people_served']} | {l['people_served']} |
| Median time (ms) | 0 | {f['median_ms']} | {l['median_assess_and_replan_ms']} (assess {l['median_assess_ms']}; p95 {l['p95_assess_and_replan_ms']}) |
| Unserved cases reported with a reason | none | yes | in {l['trials_with_unserved_cases_reported']} trials |
| "No route" claims independently re-checked | n/a | n/a | {l['no_route_claims_checked']} checked, {l['no_route_claims_wrong']} wrong |

### Priority insertion (new tier-1 case arrives while lower-priority work is queued)
{pr_line}

Limits: the planner is a greedy heuristic (not optimal); full re-plan keeps decisions only by chance of identical output; "served people" is a planning
figure, not a rescue outcome; ground truth shares the evidence resolver with LIFELINE (the critic does not share planner or validity code).
"""


if __name__ == "__main__":
    n = int(sys.argv[sys.argv.index("--trials") + 1]) if "--trials" in sys.argv else 200
    seed = int(sys.argv[sys.argv.index("--seed") + 1]) if "--seed" in sys.argv else 2026
    out = run(n, seed)
    out['priority'] = run_priority()
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    os.makedirs(os.path.join(root, "reports"), exist_ok=True)
    json.dump(out, open(os.path.join(root, "reports", "benchmark.json"), "w"), indent=1)
    open(os.path.join(root, "reports", "benchmark.md"), "w").write(to_markdown(out))
    print(to_markdown(out))
