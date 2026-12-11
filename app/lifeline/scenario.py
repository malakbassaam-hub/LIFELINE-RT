"""Scenario loading + integrity validation + gazetteer for the extractors."""
from __future__ import annotations
import json, os

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load(name: str = "ardenmere_flood") -> dict:
    path = os.path.join(HERE, "scenarios", f"{name}.json")
    with open(path, encoding="utf-8") as f:
        sc = json.load(f)
    validate(sc)
    sc["zones"] = {k: v for k, v in sc["nodes"].items() if v["type"] == "zone"}
    sc["shelters"] = sorted(k for k, v in sc["nodes"].items() if v["type"] == "shelter")
    sc["teams_by_id"] = {t["id"]: t for t in sc["teams"]}
    return sc


def validate(sc: dict) -> None:
    nodes = sc["nodes"]
    for eid, e in sc["edges"].items():
        if e["a"] not in nodes or e["b"] not in nodes or e["minutes"] <= 0:
            raise ValueError(f"edge {eid} invalid")
    for t in sc["teams"]:
        if t["base"] not in nodes or t["capacity"] <= 0:
            raise ValueError(f"team {t['id']} invalid")
    for f in sc["baseline"]["facts"]:
        kind, _, ident = f["subject"].partition(":")
        known = {"road": sc["edges"], "shelter": nodes, "team": {t["id"]: 1 for t in sc["teams"]}, "zone": nodes}[kind]
        if ident not in known:
            raise ValueError(f"baseline fact references unknown {f['subject']}")


def gazetteer(sc: dict) -> dict:
    """alias(lowercase) -> (kind, id). Longest alias is matched first by the extractor."""
    g = {}
    for nid, n in sc["nodes"].items():
        if n["type"] in ("zone", "shelter"):
            g[nid.lower()] = (n["type"], nid)
            g[n["name"].lower()] = (n["type"], nid)
            for a in n.get("aliases", []):
                g[a.lower()] = (n["type"], nid)
    for eid, e in sc["edges"].items():
        g[eid.lower()] = ("road", eid)
        g[e["name"].lower()] = ("road", eid)
    for t in sc["teams"]:
        g[t["id"].lower()] = ("team", t["id"])
        for a in t.get("aliases", []):
            g[a.lower()] = ("team", t["id"])
    return g
