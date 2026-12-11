"""Evidence store + deterministic resolution (conflicts, staleness, corroboration).

Rules (declared, testable):
 R1 per source, only the latest observation counts.
 R2 observations older than the attribute TTL are stale and cannot create conflicts.
 R3 STATE attrs: the newest live observation N wins unless a differing live observation outranks
    every source backing N's value, or equals that rank within CONFLICT_WINDOW minutes -> DISPUTED.
    Disputed planning values are conservative (road closed, team unavailable, min capacity).
 R4 AGG attrs (people, vulnerable, hazard): the highest-trust tier present decides; max inside tier.
 R5 verified = rank>=3 source, or >=2 distinct sources agreeing; otherwise unverified.
"""
from __future__ import annotations
from .model import (Evidence, Resolved, SOURCE_RANK, ATTR_TTL, CONFLICT_WINDOW, STATE_ATTRS, AGG_ATTRS)


class EvidenceStore:
    def __init__(self):
        self.items: list[Evidence] = []

    def add(self, report_id, subject, attr, value, observed_at, source_id, source_class, quote) -> Evidence:
        ev = Evidence(f"E{len(self.items) + 1:03d}", report_id, subject, attr, value, observed_at,
                      source_id, source_class, quote)
        self.items.append(ev)
        return ev

    def get(self, evidence_id: str) -> Evidence | None:
        for e in self.items:
            if e.id == evidence_id:
                return e
        return None

    def keys(self) -> set:
        return {(e.subject, e.attr) for e in self.items}

    def for_key(self, subject: str, attr: str) -> list[Evidence]:
        return [e for e in self.items if e.subject == subject and e.attr == attr]

    # ------------------------------------------------------------------
    def resolve(self, subject: str, attr: str, now: int) -> Resolved:
        obs = self.for_key(subject, attr)
        r = Resolved(subject, attr)
        if not obs:
            return r
        latest: dict[str, Evidence] = {}
        for e in sorted(obs, key=lambda x: (x.observed_at, x.id)):
            latest[e.source_id] = e                                   # R1
        ttl = ATTR_TTL.get(attr, 60)
        live = [e for e in latest.values() if now - e.observed_at <= ttl]
        if not live:                                                    # R2
            newest = max(latest.values(), key=lambda x: (x.observed_at, x.rank))
            r.value, r.status, r.evidence_ids = newest.value, "stale", [newest.id]
            r.note = f"last observed {now - newest.observed_at} min ago (limit {ttl})"
            r.values = [newest.value]
            return r
        if attr in AGG_ATTRS:
            return self._resolve_agg(r, live, attr)
        return self._resolve_state(r, live, attr)

    def _resolve_state(self, r: Resolved, live: list, attr: str) -> Resolved:
        newest = max(live, key=lambda x: (x.observed_at, x.rank))
        diffs = [e for e in live if e.value != newest.value]
        distinct = sorted({str(e.value) for e in live})
        r.values = [e.value for e in sorted(live, key=lambda x: x.id)]
        r.values = list(dict.fromkeys(r.values))
        group = [e for e in live if e.value == newest.value]
        gmax = max(e.rank for e in group)       # best source that backs the newest value
        blockers = [e for e in diffs if e.rank > gmax or
                    (e.rank == gmax and newest.observed_at - e.observed_at <= CONFLICT_WINDOW)]
        if blockers:                                                   # R3
            r.status = "disputed"
            r.evidence_ids = sorted({newest.id, *[e.id for e in blockers]})
            vals = [newest.value] + [e.value for e in blockers]
            r.value = self._conservative(attr, vals)
            r.note = "conflicting: " + " vs ".join(
                f"{e.value} ({e.source_class} {e.source_id}, t={e.observed_at})" for e in [newest, *blockers])
            return r
        r.value = newest.value
        agree = [e for e in live if e.value == newest.value]
        r.evidence_ids = sorted(e.id for e in agree)
        r.status = "verified" if (max(e.rank for e in agree) >= 3 or len({e.source_id for e in agree}) >= 2) else "unverified"
        if diffs:
            r.note = "newer observation supersedes earlier different value"
        return r

    @staticmethod
    def _conservative(attr: str, vals: list):
        if attr == "status":
            return "closed" if "closed" in vals else vals[0]
        if attr == "available":
            return False if False in vals else vals[0]
        if attr == "free_places":
            return min(vals)
        return vals[0]

    def _resolve_agg(self, r: Resolved, live: list, attr: str) -> Resolved:
        top = max(e.rank for e in live)
        floor = 3 if top >= 3 else (2 if top >= 2 else 1)
        tier = [e for e in live if e.rank >= floor]
        r.evidence_ids = sorted(e.id for e in tier)
        if attr == "hazard":
            r.value = "rising" if any(e.value == "rising" for e in tier) else "stable"
        else:
            r.value = max(int(e.value) for e in tier)
        r.values = sorted({e.value for e in live}, key=str)
        r.status = "verified" if (top >= 3 or len({e.source_id for e in tier}) >= 2) else "unverified"
        if len(r.values) > 1:
            r.note = f"estimates differ: {', '.join(str(v) for v in r.values)}; highest-trust tier used"
        return r
