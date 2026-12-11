"""Append-only, hash-chained provenance ledger (tamper evident, not tamper proof)."""
from __future__ import annotations
import hashlib, json

GENESIS = "0" * 64


class Ledger:
    def __init__(self):
        self.entries: list[dict] = []

    def append(self, kind: str, actor: str, data: dict, at: int = 0) -> dict:
        prev = self.entries[-1]["hash"] if self.entries else GENESIS
        body = {"seq": len(self.entries), "kind": kind, "actor": actor, "at": at,
                "data": data, "prev": prev}
        body["hash"] = self._digest(body)
        self.entries.append(body)
        return body

    @staticmethod
    def _digest(body: dict) -> str:
        core = {k: body[k] for k in ("seq", "kind", "actor", "at", "data", "prev")}
        raw = json.dumps(core, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(raw.encode()).hexdigest()

    def verify(self) -> dict:
        prev = GENESIS
        for i, e in enumerate(self.entries):
            if e["prev"] != prev or e["seq"] != i or self._digest(e) != e["hash"]:
                return {"ok": False, "broken_at": i, "length": len(self.entries)}
            prev = e["hash"]
        return {"ok": True, "broken_at": None, "length": len(self.entries), "head": prev}
