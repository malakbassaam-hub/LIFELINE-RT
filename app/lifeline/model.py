"""Core data contracts and the declared rule constants. Stdlib only.

All times are scenario minutes (int). Mission times are minutes after dispatch (T+0).
"""
from __future__ import annotations
from dataclasses import dataclass, field, asdict
from typing import Any

# Source trust ranks (declared rule, shown in the UI). 'registry' is the synthetic baseline prior: any live report outranks it.
SOURCE_RANK = {"official": 4, "field_team": 3, "facility": 3, "operator": 3, "citizen": 2, "unverified": 1, "registry": 1}
# How long an observation stays "live" before it is stale (minutes).
ATTR_TTL = {"status": 90, "free_places": 120, "available": 90, "people_in_need": 60, "vulnerable": 60, "hazard": 45}
CONFLICT_WINDOW = 20           # equal-rank contradictions closer than this are disputes
STATE_ATTRS = {"status", "free_places", "available"}      # one truth at a time; may be disputed
AGG_ATTRS = {"people_in_need", "vulnerable", "hazard"}    # estimates; highest-trust tier decides
ALLOWED_ATTRS = {"road": {"status"}, "shelter": {"free_places"}, "team": {"available"},
                 "zone": {"people_in_need", "vulnerable", "hazard"}}
LOAD_MIN = 5
UNLOAD_MIN = 5
SLA_MIN = {1: 60, 2: 120, 3: 240}   # soft response targets by priority tier (warnings only)


@dataclass(frozen=True)
class Evidence:
    id: str
    report_id: str
    subject: str          # e.g. "road:R5"
    attr: str             # e.g. "status"
    value: Any
    observed_at: int
    source_id: str
    source_class: str
    quote: str

    @property
    def rank(self) -> int:
        return SOURCE_RANK.get(self.source_class, 1)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Report:
    id: str
    source_id: str
    source_class: str
    received_at: int
    text: str
    status: str = "received"   # extracted|duplicate|echo|quarantined|extraction_failed|no_claims
    extractor: str = ""
    note: str = ""
    dup_of: str | None = None
    flags: list = field(default_factory=list)
    claims: list = field(default_factory=list)   # [{subject, attr, value, evidence_id}]

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Resolved:
    """Result of resolving all evidence for one (subject, attr) at a point in time."""
    subject: str
    attr: str
    value: Any = None            # planning value (conservative when disputed)
    status: str = "unknown"      # verified|unverified|disputed|stale|unknown
    evidence_ids: list = field(default_factory=list)
    note: str = ""
    values: list = field(default_factory=list)   # distinct competing values (for display)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Dep:
    """Snapshot of one piece of evidence a decision relied on when it was made."""
    subject: str
    attr: str
    value: Any
    status: str
    evidence_ids: list

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Decision:
    id: str
    team: str
    zone: str
    shelter: str
    people: int
    route: list            # full node path: origin -> zone -> shelter
    edges: list            # road ids along the route, in order
    start: int
    eta_pickup: int
    eta_dropoff: int
    end: int
    origin: str
    after: str | None      # previous mission of the same team (sequence dependency)
    tier: int
    rank: int              # global priority order at planning time
    rationale: str
    deps: list = field(default_factory=list)
    tripwires: list = field(default_factory=list)
    warnings: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Unserved:
    zone: str
    people: int
    code: str       # NO_TEAM|NO_ROUTE|NO_ROUTE_TO_SHELTER|SHELTER_FULL|NEEDS_VERIFICATION|NEEDS_INFO
    reason: str
    evidence_ids: list = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Plan:
    id: str
    version: int
    decisions: list
    unserved: list
    note: str = ""

    def to_dict(self) -> dict:
        return {"id": self.id, "version": self.version, "note": self.note,
                "decisions": [d.to_dict() for d in self.decisions],
                "unserved": [u.to_dict() for u in self.unserved]}
