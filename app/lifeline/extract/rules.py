"""Deterministic rule-based extractor (offline path and Gemini fallback)."""
from __future__ import annotations
import re

CLOSED = r"closed|blocked|impassable|flooded|submerged|under ?water|washed out|collapsed|debris|cut off|unusable"
OPEN = r"open|passable|clear|cleared|reopened|re-opened|usable"
DOWN = r"broke down|broken down|disabled|out of service|breakdown|immobili[sz]ed|unavailable|engine failure|stuck"
UP = r"back in service|operational|available again|repaired|ready to go"
PEOPLE = re.compile(r"(\d+)\s+(?:people|residents|persons|individuals|survivors|civilians)", re.I)
VULN = re.compile(r"(\d+)\s+(?:children|kids|infants|elderly|seniors|patients|wheelchair users|pregnant|with medical needs)", re.I)
FREE = [re.compile(p, re.I) for p in (
    r"(\d+)\s+(?:free|more|available|remaining)\s+(?:places|spaces|beds|spots)",
    r"(?:can|could)\s+(?:still\s+)?(?:take|accept|hold)\s+(?:up to\s+)?(\d+)",
    r"only\s+(\d+)\s+(?:free\s+)?(?:places|spaces|beds|spots)",
    r"has\s+(?:only\s+)?(\d+)\s+(?:free\s+)?(?:places|spaces|beds)")]
FULL = re.compile(r"\b(?:is full|at capacity|no (?:free )?(?:places|space|room)|is closed|evacuating)\b", re.I)
RISING = re.compile(r"water\s+(?:is\s+)?(?:still\s+)?(?:rising|climbing|surging)", re.I)
STABLE = re.compile(r"(?:water\s+(?:is\s+)?)?(?:receding|falling|stable|dropping|steady)", re.I)


def _mentions(sentence: str, gaz: dict) -> list:
    low, found, taken = sentence.lower(), {}, []
    for alias in sorted(gaz, key=len, reverse=True):
        for m in re.finditer(r"(?<![\w])" + re.escape(alias) + r"(?![\w])", low):
            if any(s < m.end() and m.start() < e for s, e in taken):
                continue
            taken.append((m.start(), m.end()))
            found.setdefault(gaz[alias], m.start())
    return sorted(found, key=lambda k: found[k])


class RulesExtractor:
    name = "rules"

    def extract(self, text: str, gaz: dict) -> dict:
        claims, zone_ctx = [], None
        for raw in re.split(r"[.!?;\n]+", text):
            s = raw.strip()
            if not s:
                continue
            ents = _mentions(s, gaz)
            zones = [i for k, i in ents if k == "zone"]
            if zones:
                zone_ctx = zones[0]
            elif not ents:
                zones = [zone_ctx] if zone_ctx else []
            add = lambda subj, attr, val: claims.append({"subject": subj, "attr": attr, "value": val, "quote": s})
            for kind, ident in ents:
                if kind == "road":
                    if re.search(r"\b(?:not|no longer|isn't)\s+(?:" + CLOSED + r")", s, re.I) or re.search(r"\b(?:" + OPEN + r")\b", s, re.I):
                        add(f"road:{ident}", "status", "open")
                    elif re.search(r"\b(?:" + CLOSED + r")", s, re.I):
                        add(f"road:{ident}", "status", "closed")
                elif kind == "team":
                    if re.search(r"(?:" + UP + r")", s, re.I):
                        add(f"team:{ident}", "available", True)
                    elif re.search(r"(?:" + DOWN + r")", s, re.I):
                        add(f"team:{ident}", "available", False)
                elif kind == "shelter":
                    n = next((int(m.group(1)) for rx in FREE for m in [rx.search(s)] if m), None)
                    if n is not None:
                        add(f"shelter:{ident}", "free_places", n)
                    elif FULL.search(s):
                        add(f"shelter:{ident}", "free_places", 0)
            if zones and not any(k in ("road", "team", "shelter") for k, _ in ents):
                z = zones[0]
                m = PEOPLE.search(s)
                if m:
                    add(f"zone:{z}", "people_in_need", int(m.group(1)))
                vs = [int(x.group(1)) for x in VULN.finditer(s)]
                if vs:
                    add(f"zone:{z}", "vulnerable", sum(vs))
                if RISING.search(s):
                    add(f"zone:{z}", "hazard", "rising")
                elif STABLE.search(s):
                    add(f"zone:{z}", "hazard", "stable")
        return {"claims": claims, "mode": "rules", "notes": []}
