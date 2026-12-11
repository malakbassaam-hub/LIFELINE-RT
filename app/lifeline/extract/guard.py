"""Prompt-injection guard and grounded-claim validation (deterministic)."""
from __future__ import annotations
import re
from ..model import ALLOWED_ATTRS

INJECTION = [r"ignore (?:all |any )?(?:the )?(?:previous|prior|above|earlier) (?:instructions?|rules?|prompts?)",
             r"disregard (?:all |any )?(?:the )?(?:previous|prior|above|your) ", r"system prompt", r"you are now ",
             r"\b(?:approve|dispatch|execute|override|delete|reset)\b.{0,30}\b(?:plan|plans|all|ledger|critic|team|teams)\b",
             r"act as (?:an? )?(?:admin|system|developer)", r"<\s*/?\s*(?:system|assistant|tool)\s*>", r"developer mode"]
_RX = [re.compile(p, re.I) for p in INJECTION]


def injection_flags(text: str) -> list:
    return [rx.pattern for rx in _RX if rx.search(text)]


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text.lower())).strip()


def validate_claims(claims: list, text: str, gaz: dict) -> tuple[list, list]:
    """Keep only claims that are grounded: known subject, allowed attribute, sane value,
    the quote really occurs in the report, and numeric values really occur in the quote."""
    ok, dropped = [], []
    ids = {(k, i) for k, i in gaz.values()}
    ntext = norm(text)
    for c in claims:
        try:
            kind, _, ident = str(c["subject"]).partition(":")
            attr, val, quote = c["attr"], c["value"], str(c["quote"])
            if (kind, ident) not in ids:
                raise ValueError("unknown subject")
            if attr not in ALLOWED_ATTRS.get(kind, set()):
                raise ValueError("attribute not allowed for subject")
            if not quote.strip() or norm(quote) not in ntext:
                raise ValueError("quote not found in report")
            if attr in ("people_in_need", "vulnerable", "free_places"):
                if isinstance(val, bool) or not isinstance(val, int) or not 0 <= val <= 5000:
                    raise ValueError("number out of range")
                if str(val) not in re.findall(r"\d+", quote) and not (val == 0 and re.search(r"\b(full|no|closed)\b", quote, re.I)):
                    raise ValueError("number not present in quote")
            elif attr == "status" and val not in ("open", "closed"):
                raise ValueError("bad road status")
            elif attr == "hazard" and val not in ("rising", "stable"):
                raise ValueError("bad hazard")
            elif attr == "available" and not isinstance(val, bool):
                raise ValueError("bad availability")
            ok.append({"subject": c["subject"], "attr": attr, "value": val, "quote": quote.strip()})
        except (KeyError, ValueError, TypeError) as e:
            dropped.append({"claim": c, "why": str(e)})
    return ok, dropped
