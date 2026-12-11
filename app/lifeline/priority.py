"""Priority analyst: declared, deterministic triage rules (no model, no invented scores).

Tier 1: water rising AND vulnerable people present.   Tier 2: water rising OR vulnerable present.
Tier 3: everything else.  Order inside a tier: more vulnerable, then more people, then earlier report.
"""
from __future__ import annotations
from dataclasses import dataclass


@dataclass
class Case:
    zone: str
    people: int
    vulnerable: int
    hazard: str
    tier: int
    rationale: str
    first_seen: int
    status: str      # verified|unverified (head-count trust)
    order: int = 0


def rank_cases(world) -> tuple[list[Case], list[dict]]:
    cases, needs_info = [], []
    for zid in sorted(world.s["zones"]):
        z = world.zone(zid)
        if not z["has_any"]:
            continue
        rising = z["hazard"] == "rising"
        if z["people"] is None:
            if rising or z["vulnerable"] > 0:
                ev = z["hazard_res"].evidence_ids + z["vuln_res"].evidence_ids
                needs_info.append({"zone": zid, "evidence_ids": ev,
                                   "reason": "Distress reported but head-count is missing; ask for a count before planning."})
            continue
        if z["people"] <= 0:
            continue
        tier = 1 if (rising and z["vulnerable"] > 0) else 2 if (rising or z["vulnerable"] > 0) else 3
        bits = []
        if rising:
            bits.append("water rising")
        if z["vulnerable"] > 0:
            bits.append(f"{z['vulnerable']} vulnerable")
        why = " + ".join(bits) if bits else "no escalating hazard reported"
        cases.append(Case(zid, z["people"], z["vulnerable"], z["hazard"], tier,
                          f"Tier {tier}: {why}", z["first_seen"] or 0, z["people_status"]))
    cases.sort(key=lambda c: (c.tier, -c.vulnerable, -c.people, c.first_seen, c.zone))
    for i, c in enumerate(cases):
        c.order = i
    return cases, needs_info
