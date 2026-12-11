"""A read-only view of the world at a moment in time, derived from evidence.

The planner, validity engine and critic all read the world through this one class, so a
rule such as "disputed road = unusable" lives in exactly one place.
"""
from __future__ import annotations
from .evidence import EvidenceStore
from .network import Network


class World:
    def __init__(self, scenario: dict, store: EvidenceStore, now: int, optimistic=None):
        self.s, self.store, self.now = scenario, store, now
        self.net = Network(scenario["nodes"], scenario["edges"])
        self.opt = optimistic   # None | True (all disputed keys) | set of (subject, attr)
        self._cache: dict = {}

    def res(self, subject: str, attr: str):
        k = (subject, attr)
        if k not in self._cache:
            self._cache[k] = self.store.resolve(subject, attr, self.now)
        return self._cache[k]

    def _optimistic(self, subject, attr) -> bool:
        return self.opt is True or (isinstance(self.opt, (set, frozenset)) and (subject, attr) in self.opt)

    # --- roads -----------------------------------------------------------
    def road_usable(self, eid: str) -> bool:
        r = self.res(f"road:{eid}", "status")
        if r.status == "disputed" and self._optimistic(r.subject, r.attr):
            return True
        return r.value == "open"

    # --- shelters / teams ------------------------------------------------
    def free_places(self, sid: str) -> int:
        r = self.res(f"shelter:{sid}", "free_places")
        if r.status == "disputed" and self._optimistic(r.subject, r.attr):
            return max(int(v) for v in r.values)
        return int(r.value or 0)

    def team_available(self, tid: str) -> bool:
        r = self.res(f"team:{tid}", "available")
        if r.status == "disputed" and self._optimistic(r.subject, r.attr):
            return True
        return bool(r.value)

    # --- zones -----------------------------------------------------------
    def zone(self, zid: str) -> dict:
        p = self.res(f"zone:{zid}", "people_in_need")
        v = self.res(f"zone:{zid}", "vulnerable")
        h = self.res(f"zone:{zid}", "hazard")
        firsts = [e.observed_at for a in ("people_in_need", "vulnerable", "hazard")
                  for e in self.store.for_key(f"zone:{zid}", a)]
        return {"id": zid, "people": None if p.status == "unknown" else int(p.value),
                "vulnerable": 0 if v.status == "unknown" else int(v.value),
                "hazard": "unknown" if h.status == "unknown" else h.value,
                "people_status": p.status, "first_seen": min(firsts) if firsts else None,
                "has_any": bool(firsts), "people_res": p, "vuln_res": v, "hazard_res": h}

    def disputed_keys(self) -> list:
        return sorted(k for k in self.store.keys() if self.res(*k).status == "disputed")
