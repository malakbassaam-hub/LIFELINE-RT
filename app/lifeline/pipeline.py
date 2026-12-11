"""Session: the multi-agent pipeline, state machine, provenance and snapshot for the UI.

Logical agents (only the Collector may use a language model):
  Collector         guard -> dedupe -> extract (Gemini or rules) -> grounded-claim validation
  Verifier          evidence resolution: conflicts, staleness, corroboration (deterministic)
  Priority Analyst  declared triage tiers (deterministic)
  Adaptive Planner  constrained greedy planner (deterministic)
  Validity Engine   dependency-tracked impact analysis (deterministic)
  Independent Critic constraint re-derivation (deterministic)
"""
from __future__ import annotations
import copy, os, re, time
from . import scenario as scn
from .evidence import EvidenceStore
from .extract import RulesExtractor, GeminiExtractor, ExtractionError, injection_flags, validate_claims, norm
from .ledger import Ledger
from .model import Report, SOURCE_RANK
from .planner import make_plan, IdGen
from .priority import rank_cases
from .replan import replan as do_replan
from .critic import review as do_review
from .validity import assess, label
from .world import World
from . import briefing as brf

DUP_WINDOW = 30


class SessionError(Exception):
    pass


def default_extractor():
    if os.environ.get("LIFELINE_EXTRACTOR", "rules").lower() == "gemini":
        g = GeminiExtractor()
        if g.configured:
            return g
    return RulesExtractor()


class Session:
    def __init__(self, scenario_name="ardenmere_flood", extractor=None, fallback=True):
        self.scenario_name, self.extractor = scenario_name, extractor or default_extractor()
        self.fallback = fallback
        self.reset()

    # ------------------------------------------------------------ lifecycle
    def reset(self):
        self.sc = scn.load(self.scenario_name)
        self.gaz = scn.gazetteer(self.sc)
        self.store, self.ledger = EvidenceStore(), Ledger()
        self.reports: list[Report] = []
        self.now, self.idgen, self.version = 0, IdGen(), 0
        self.plan = self.prev_plan = None
        self.impact = self.diff = None
        self.approval = {"state": "none", "history": []}
        self.trace: list = []
        self.draft, self.history, self.brief = None, [], None
        self.llm = {"calls": 0, "ok": 0, "fallback": 0, "failed": 0, "last_error": ""}
        self.phase_done, self.console_n = 0, 0
        self.ledger.append("session_started", "system", {"scenario": self.sc["id"], "synthetic": True})
        b = self.sc["baseline"]
        rep = Report("BASE", b["source_id"], b["source_class"], b["at"], b["text"], status="extracted", extractor="baseline")
        for f in b["facts"]:
            ev = self.store.add("BASE", f["subject"], f["attr"], f["value"], b["at"], b["source_id"], b["source_class"], b["text"])
            rep.claims.append({"subject": f["subject"], "attr": f["attr"], "value": f["value"], "evidence_id": ev.id})
        self.reports.append(rep)
        self.ledger.append("baseline_loaded", "system", {"facts": len(b["facts"])})

    def world(self, optimistic=None) -> World:
        return World(self.sc, self.store, self.now, optimistic)

    def _t(self, agent, task, tool, status, summary, t0, detail=None):
        self.trace.append({"n": len(self.trace) + 1, "agent": agent, "task": task, "tool": tool, "status": status,
                           "summary": summary, "ms": round((time.perf_counter() - t0) * 1000, 1), "at": self.now,
                           "detail": detail or {}})

    # ------------------------------------------------------------ collector
    def ingest(self, text: str, source_id="console", source_class="citizen", at=None, report_id=None, extractor=None) -> Report:
        if source_class not in SOURCE_RANK or source_class == "registry":
            raise SessionError(f"unknown source class {source_class}")
        text = (text or "").strip()
        if not text or len(text) > 2000:
            raise SessionError("report text must be 1-2000 characters")
        ex = extractor or self.extractor
        t0 = time.perf_counter()
        at = self.now if at is None else int(at)
        self.now = max(self.now, at)
        if report_id is None:
            self.console_n += 1
            report_id = f"c{self.console_n}"
        rep = Report(report_id, source_id, source_class, at, text)
        self.reports.append(rep)
        self.ledger.append("report_received", source_id, {"report": rep.id, "class": source_class}, at)
        flags = injection_flags(text)
        if flags:
            rep.status, rep.flags = "quarantined", flags
            rep.note = "Instruction-like text detected. Quarantined: no evidence was extracted and nothing was executed."
            self.ledger.append("report_quarantined", "collector", {"report": rep.id, "flags": len(flags)}, at)
            self._t("Collector", f"Screen report {rep.id}", "guard", "blocked", "Prompt-injection pattern; report quarantined", t0)
            return rep
        dup = self._duplicate_of(rep)
        if dup:
            rep.status, rep.dup_of, rep.note = dup[0], dup[1].id, dup[2]
            self.ledger.append(f"report_{dup[0]}", "collector", {"report": rep.id, "of": dup[1].id}, at)
            self._t("Collector", f"Deduplicate {rep.id}", "token-overlap", "ok", rep.note, t0)
            return rep
        try:
            res, dropped = self._extract(rep, ex)
        except ExtractionError as e:
            rep.status, rep.extractor, rep.note = "extraction_failed", "none", f"Extraction failed ({e.code}). Nothing was inferred; review by a person is required."
            self.ledger.append("extraction_failed", "collector", {"report": rep.id, "code": e.code}, at)
            self._t("Collector", f"Extract {rep.id}", ex.name, "failed", rep.note, t0, {"code": e.code})
            return rep
        rep.extractor = res["mode"]
        ids = []
        for c in res["claims"]:
            ev = self.store.add(rep.id, c["subject"], c["attr"], c["value"], at, source_id, source_class, c["quote"])
            rep.claims.append({"subject": c["subject"], "attr": c["attr"], "value": c["value"], "evidence_id": ev.id})
            ids.append(ev.id)
        rep.status = "extracted" if ids else "no_claims"
        if not ids:
            rep.note = "No supported claims found in this report."
        self.ledger.append("evidence_added", "collector", {"report": rep.id, "evidence": ids, "dropped": len(dropped)}, at)
        self._t("Collector", f"Extract {rep.id}", rep.extractor, "ok", f"{len(ids)} claim(s) kept, {len(dropped)} dropped by validation", t0, {"dropped": dropped})
        self._after_evidence()
        return rep

    def _extract(self, rep, extractor=None):
        ex = extractor or self.extractor
        live = ex.name != "rules"
        try:
            res = ex.extract(rep.text, self.gaz)
            if live:
                self.llm["calls"] += 1; self.llm["ok"] += 1
        except ExtractionError as e:
            if live:
                self.llm["calls"] += 1; self.llm["last_error"] = e.code
                self.llm["fallback" if self.fallback else "failed"] += 1
            if self.fallback and ex.name != "rules":
                res = RulesExtractor().extract(rep.text, self.gaz)
                res["mode"] = f"rules (fallback after {e.code})"
            else:
                raise
        ok, dropped = validate_claims(res["claims"], rep.text, self.gaz)
        res["claims"] = ok
        return res, dropped

    def _duplicate_of(self, rep: Report):
        toks = set(norm(rep.text).split())
        for p in reversed(self.reports[:-1]):
            if p.status not in ("extracted", "no_claims") or p.id == "BASE" or rep.received_at - p.received_at > DUP_WINDOW:
                continue
            o = set(norm(p.text).split())
            j = len(toks & o) / max(1, len(toks | o))
            if p.source_id == rep.source_id and j >= 0.8:
                return "duplicate", p, f"Repeat of {p.id} from the same reporter; counted once."
            if p.source_id != rep.source_id and j >= 0.92:
                return "echo", p, f"Copy of {p.id} from a different source; not counted as independent corroboration."
        return None

    # ------------------------------------------------------------ analysis
    def _after_evidence(self):
        if not self.plan:
            return
        t0 = time.perf_counter()
        self.impact = assess(self.plan, self.world())
        c = self.impact["counts"]
        self.ledger.append("impact_assessed", "validity_engine", {"counts": c, "people_at_risk": self.impact["people_at_risk"]}, self.now)
        self._t("Validity Engine", "Assess decisions against new evidence", "dependency-graph", "ok",
                f"{c.get('invalid', 0)} invalid, {c.get('blocked_unverified', 0)} blocked, {c.get('retime', 0)} re-time, {c.get('unchanged', 0)} untouched", t0)
        self.draft = None
        if self.impact["needs_replan"]:
            self._make_draft()
        if self.approval["state"] == "approved" and self.impact["needs_replan"]:
            self._set_approval("revoked", "system", "New evidence invalidated parts of the approved plan.")

    def _make_draft(self):
        """Autonomous step: the planner prepares a repair and the critic checks it. A person still decides."""
        t0 = time.perf_counter()
        w, gen = self.world(), IdGen(self.idgen.n)
        plan, diff = do_replan(self.plan, self.impact, w, gen, self.version + 1, f"P{self.version + 1}")
        rv = do_review(plan, w)
        self.draft = {"plan": plan, "diff": diff, "review": rv, "evidence_n": len(self.store.items), "now": self.now, "idn": gen.n}
        self._t("Adaptive Planner", "Prepare draft re-plan (autonomous, not applied)", "minimal-change", "ok",
                f"draft keeps {len(diff['kept'])}, removes {len(diff['removed'])}, adds {len(diff['added'])}", t0)
        self._t("Independent Critic", "Review the draft", "constraint-recheck", "ok" if rv["passed"] else "rejected",
                "draft passes all checks" if rv["passed"] else f"draft has {len(rv['violations'])} violation(s)", t0)

    def propose(self):
        t0 = time.perf_counter()
        w = self.world()
        cases, needs = rank_cases(w)
        self._t("Priority Analyst", "Rank cases by declared tiers", "rules", "ok", f"{len(cases)} case(s) ranked, {len(needs)} need more information", t0)
        t1 = time.perf_counter()
        self.version += 1
        self.prev_plan = None if not self.plan else self.plan
        self.plan = make_plan(w, [], self.idgen, self.version, f"P{self.version}")
        self.impact = self.diff = self.draft = None
        self._t("Adaptive Planner", "Build initial plan", "constrained-greedy", "ok",
                f"{len(self.plan.decisions)} mission(s), {len(self.plan.unserved)} unserved case(s)", t1)
        self._critic_and_log("plan_proposed")

    def replan(self):
        if not self.plan:
            raise SessionError("There is no plan to re-plan yet.")
        if not self.impact:
            self.impact = assess(self.plan, self.world())
        t0 = time.perf_counter()
        w = self.world()
        old, d = self.plan, self.draft
        if d and d["evidence_n"] == len(self.store.items) and d["now"] == self.now:
            new, diff, self.idgen.n = d["plan"], d["diff"], d["idn"]
            self.version = new.version
        else:
            self.version += 1
            new, diff = do_replan(old, self.impact, w, self.idgen, self.version, f"P{self.version}")
        self.draft = None
        self.prev_plan, self.plan, self.diff, self.impact = old, new, diff, None
        self._t("Adaptive Planner", "Re-plan affected demand only", "minimal-change", "ok",
                f"kept {len(diff['kept'])}, removed {len(diff['removed'])}, added {len(diff['added'])}", t0)
        self._critic_and_log("plan_replanned", diff_summary={k: len(diff[k]) for k in ("kept", "removed", "added")})

    def _remember_plan(self):
        self.history.append({"version": self.plan.version, "at": self.now, "plan": copy.deepcopy(self.plan)})

    def _critic_and_log(self, kind, **extra):
        self._remember_plan()
        t0 = time.perf_counter()
        rv = do_review(self.plan, self.world())
        self._t("Independent Critic", "Re-derive all hard constraints", "constraint-recheck", "ok" if rv["passed"] else "rejected",
                "all checks passed" if rv["passed"] else f"{len(rv['violations'])} violation(s); plan rejected", t0)
        self.ledger.append(kind, "planner", {"plan": self.plan.id, "decisions": len(self.plan.decisions), "critic_passed": rv["passed"], **extra}, self.now)
        self._set_approval("pending" if rv["passed"] else "blocked", "system", "Plan proposed" if rv["passed"] else "Critic rejected the plan")

    def review(self):
        return do_review(self.plan, self.world()) if self.plan else None

    # ------------------------------------------------------------ approval
    def _set_approval(self, state, actor, note):
        self.approval["state"] = state
        self.approval["history"].append({"state": state, "actor": actor, "note": note, "at": self.now, "plan": self.plan.id if self.plan else None})
        self.ledger.append(f"approval_{state}", actor, {"note": note, "plan": self.plan.id if self.plan else None}, self.now)

    def decide(self, action: str, note="", acknowledge=False, actor="operator"):
        if not self.plan:
            raise SessionError("There is no plan to decide on.")
        rv = self.review()
        if action == "approve":
            if not rv["passed"]:
                raise SessionError("The critic rejected this plan; it cannot be approved.")
            if self.impact and self.impact["needs_replan"]:
                raise SessionError("New evidence affects this plan; re-plan before approving.")
            if rv["warnings"] and not acknowledge:
                raise SessionError("This plan has warnings; acknowledge them to approve.")
            self._set_approval("approved", actor, note or "Approved by operator")
        elif action == "reject":
            self._set_approval("rejected", actor, note or "Rejected by operator")
        elif action == "request_review":
            self._set_approval("review_requested", actor, note or "Further review requested")
        else:
            raise SessionError("unknown action")

    # ------------------------------------------------------------ controls
    def advance(self, minutes: int):
        minutes = max(0, min(int(minutes), 240))
        self.now += minutes
        self.ledger.append("time_advanced", "operator", {"minutes": minutes, "now": self.now}, self.now)
        self._after_evidence()

    def control(self, kind: str, p: dict):
        sc, cls = self.sc, p.get("source_class", "field_team")
        at = self.now + 1
        if kind == "road":
            rid, st = p["road"], p["status"]
            if rid not in sc["edges"] or st not in ("open", "closed"):
                raise SessionError("unknown road or status")
            return self.ingest(f"Road {rid} is {st}.", "operator", "operator", at)
        if kind == "shelter":
            sid, n = p["shelter"], int(p["free"])
            if sid not in sc["shelters"] or not 0 <= n <= 5000:
                raise SessionError("unknown shelter or number")
            return self.ingest(f"{sc['nodes'][sid]['name']} now has only {n} free places.", "operator", "operator", at)
        if kind == "team":
            tid = p["team"]
            if tid not in sc["teams_by_id"]:
                raise SessionError("unknown team")
            name = sc["teams_by_id"][tid]["name"]
            txt = f"Team {name} is back in service." if p["available"] else f"Team {name} broke down, out of service."
            return self.ingest(txt, "operator", "operator", at)
        if kind == "conflict":
            rid = p["road"]
            if rid not in sc["edges"]:
                raise SessionError("unknown road")
            self.ingest(f"Road {rid} is open.", "eoc-console", "official", at)
            return self.ingest(f"Road {rid} impassable, field team reports debris.", "ft-console", "field_team", at + 2)
        if kind == "report":
            return self.ingest(p["text"], p.get("source_id", "console"), cls, at)
        raise SessionError("unknown control")

    # ------------------------------------------------------------ deterministic drill trigger
    def _planned_road(self):
        if not self.plan:
            return None
        w = self.world()
        for d in self.plan.decisions:
            for rid in d.edges:
                if w.road_usable(rid):
                    return rid
        for d in self.plan.decisions:
            for dep in d.deps:
                subject = dep.get("subject", "")
                if subject.startswith("road:") and dep.get("attr") == "status":
                    rid = subject.split(":", 1)[1]
                    if w.road_usable(rid):
                        return rid
        return None

    def _planned_team(self):
        if not self.plan:
            return None
        w = self.world()
        for d in self.plan.decisions:
            if w.team_available(d.team):
                return d.team
        return None

    def _planned_shelter(self):
        if not self.plan:
            return None
        w = self.world()
        for d in self.plan.decisions:
            if w.free_places(d.shelter) > 0:
                return d.shelter
        return None

    def _drill_trigger(self):
        """Live extraction is allowed to vary; the synthetic crisis drill must not.

        If the scenario's live-extracted updates left the current plan untouched, close one
        dependency the plan actually uses with the deterministic extractor. The report is a
        labelled synthetic drill trigger, not a real-world claim, and every claim is still
        validated by guard.validate_claims.
        """
        if not self.plan:
            return None
        t0 = time.perf_counter()
        rid = self._planned_road()
        if rid:
            kind, ident, cls = "road", rid, "field_team"
            text = f"Road {rid} is closed at the junction, flooded and impassable."
        else:
            tid = self._planned_team()
            if tid:
                kind, ident, cls = "team", tid, "field_team"
                text = f"Team {tid} is out of service, engine failure."
            else:
                sid = self._planned_shelter()
                if not sid:
                    return None
                kind, ident, cls = "shelter", sid, "facility"
                text = f"Shelter {sid} has no free places."
        rep = self.ingest(text, "scenario-drill", cls, self.now + 1,
                          report_id=f"drill{self.phase_done + 1}", extractor=RulesExtractor())
        rep.note = ("Synthetic drill trigger: live extraction left the current plan unaffected, so the "
                    "deterministic rules path closes one dependency the plan uses. This keeps the crisis and "
                    "re-planning demonstration reproducible; operator-entered reports still use the live extractor.")
        rep.extractor = "rules:scenario"
        self.ledger.append("drill_trigger", "scenario", {"target": f"{kind}:{ident}", "reason": "deterministic crisis trigger"}, self.now)
        self._t("Scenario", "Trigger a deterministic crisis dependency", "rules", "ok",
                f"Closed {kind}:{ident} so the guided re-planning drill is reproducible", t0)
        return rep

    # ------------------------------------------------------------ guided scenario
    def step(self):
        phases = self.sc["phases"]
        if self.phase_done >= len(phases):
            raise SessionError("Scenario finished. Reset to run it again.")
        ph = phases[self.phase_done]
        by_id = {r["id"]: r for r in self.sc["reports"]}
        for rid in ph["reports"]:
            r = by_id[rid]
            self.ingest(r["text"], r["source_id"], r["source_class"], r["at"], report_id=r["id"])
        if ph["action"] == "plan":
            self.propose()
        elif ph["action"] == "replan":
            self.replan()
        if ph["action"] == "impact" and (not self.impact or not self.impact["needs_replan"]):
            self._drill_trigger()
        self.phase_done += 1
        if getattr(self.extractor, "name", "") == "gemini":
            self.briefing(True)
        self.ledger.append("phase_completed", "operator", {"phase": ph["id"], "title": ph["title"]}, self.now)

    # ------------------------------------------------------------ briefing, history
    def conflicts_now(self) -> list:
        w = self.world()
        return [{"subject": k[0], "attr": k[1], **w.res(*k).to_dict()} for k in w.disputed_keys()]

    def briefing(self, use_llm=False) -> dict:
        t0 = time.perf_counter()
        self.brief = brf.write(self, use_llm)
        self.brief["signature"] = len(self.ledger.entries)
        self._t("Briefing Writer", "Write evidence-cited situation briefing", self.brief["mode"], "ok" if self.brief["mode"] != "template" or not use_llm else "fallback",
                self.brief["note"], t0, {"dropped": len(self.brief["dropped"])})
        return self.brief

    def current_brief(self) -> dict:
        if self.brief and self.brief["signature"] == len(self.ledger.entries):
            return self.brief
        b = brf.write(self, False)
        b["signature"] = len(self.ledger.entries)
        return b

    def as_of(self, t: int) -> dict:
        t = max(0, min(int(t), self.now))
        st = EvidenceStore()
        st.items = [e for e in self.store.items if e.observed_at <= t]
        w = World(self.sc, st, t)
        hist = [h for h in self.history if h["at"] <= t]
        plan = hist[-1]["plan"] if hist else None
        v = self._views(w, plan)
        return {"t": t, "plan_version": plan.version if plan else None, **v,
                "decisions": [d.to_dict() for d in plan.decisions] if plan else [],
                "reports": [r.id for r in self.reports if r.id != "BASE" and r.received_at <= t]}

    # ------------------------------------------------------------ verification queue
    def verification_queue(self) -> list:
        w, out = self.world(), []
        base = make_plan(w, [], IdGen(900), 0, "tmp")
        bs = sum(d.people for d in base.decisions)
        for key in w.disputed_keys():
            r = w.res(*key)
            alt = make_plan(self.world({key}), [], IdGen(900), 0, "tmp")
            gain = sum(d.people for d in alt.decisions) - bs
            def avg(p):
                n = sum(d.people for d in p.decisions)
                return sum(d.people * d.eta_pickup for d in p.decisions) / n if n else 0
            mins = round(avg(base) - avg(alt), 1)
            out.append({"kind": "disputed", "subject": key[0], "label": label(w, key[0]), "note": r.note, "evidence_ids": r.evidence_ids,
                        "unlock_people": gain, "unlock_minutes": mins,
                        "ask": f"Send a field check to confirm {label(w, key[0])}."})
        for zid in sorted(self.sc["zones"]):
            z = w.zone(zid)
            if z["people_status"] == "unverified":
                out.append({"kind": "unverified", "subject": f"zone:{zid}", "label": label(w, f"zone:{zid}"), "note": "Head-count rests on a single low-trust source",
                            "evidence_ids": z["people_res"].evidence_ids, "unlock_people": 0, "unlock_minutes": 0,
                            "ask": f"Ask a second source to confirm the head-count at {label(w, 'zone:' + zid)}."})
        for u in (self.plan.unserved if self.plan else []):
            if u.code == "NEEDS_INFO":
                out.append({"kind": "missing", "subject": f"zone:{u.zone}", "label": label(w, f"zone:{u.zone}"), "note": u.reason,
                            "evidence_ids": u.evidence_ids, "unlock_people": 0, "unlock_minutes": 0,
                            "ask": f"Ask for a head-count at {label(w, 'zone:' + u.zone)}."})
        out.sort(key=lambda x: (-x["unlock_people"], -x["unlock_minutes"], x["label"]))
        return out

    # ------------------------------------------------------------ snapshot
    def _views(self, w, plan) -> dict:
        sc = self.sc
        covered, unserved = {}, {}
        if plan:
            for d in plan.decisions:
                covered[d.zone] = covered.get(d.zone, 0) + d.people
            unserved = {u.zone: u for u in plan.unserved}
        cases, _ = rank_cases(w)
        tier = {c.zone: c.tier for c in cases}
        roads = []
        for eid, e in sc["edges"].items():
            r = w.res(f"road:{eid}", "status")
            roads.append({"id": eid, **e, "state": r.status, "value": r.value, "note": r.note, "evidence_ids": r.evidence_ids})
        zones = []
        for zid, n in sc["zones"].items():
            z = w.zone(zid)
            zones.append({"id": zid, "name": n["name"], "x": n["x"], "y": n["y"], "people": z["people"], "vulnerable": z["vulnerable"],
                          "hazard": z["hazard"], "state": z["people_status"], "covered": covered.get(zid, 0),
                          "tier": tier.get(zid), "unserved": unserved[zid].to_dict() if zid in unserved else None,
                          "note": z["people_res"].note, "seen": z["has_any"]})
        load = {}
        for d in (plan.decisions if plan else []):
            load[d.shelter] = load.get(d.shelter, 0) + d.people
        shelters = []
        for sid in sc["shelters"]:
            r = w.res(f"shelter:{sid}", "free_places")
            n = sc["nodes"][sid]
            shelters.append({"id": sid, "name": n["name"], "x": n["x"], "y": n["y"], "free": w.free_places(sid), "state": r.status,
                             "committed": load.get(sid, 0), "note": r.note})
        teams = []
        for t in sc["teams"]:
            r = w.res(f"team:{t['id']}", "available")
            teams.append({**{k: t[k] for k in ("id", "name", "base", "capacity")}, "available": w.team_available(t["id"]), "state": r.status, "note": r.note})
        return {"roads": roads, "zones": zones, "shelters": shelters, "teams": teams}

    def snapshot(self) -> dict:
        w, sc = self.world(), self.sc
        plan, imp = self.plan, self.impact
        rv = self.review()
        views = self._views(w, plan)
        roads, zones, shelters, teams = views['roads'], views['zones'], views['shelters'], views['teams']
        decisions = []
        if plan:
            for d in plan.decisions:
                x = d.to_dict()
                x["impact"] = imp["decisions"].get(d.id) if imp else None
                decisions.append(x)
        status = "NO_PLAN"
        if plan:
            status = ("REJECTED_BY_CRITIC" if rv and not rv["passed"] else "NEEDS_REPLAN" if imp and imp["needs_replan"]
                      else "APPROVED" if self.approval["state"] == "approved" else "VALIDATED")
            if rv and not rv["passed"] and imp and imp["needs_replan"]:
                status = "NEEDS_REPLAN"
        phases = sc["phases"]
        nxt = phases[self.phase_done] if self.phase_done < len(phases) else None
        conflicts = self.conflicts_now()
        dr = self.draft
        draft = None
        if dr:
            kept_ids = {k["id"] for k in dr["diff"]["kept"]}
            draft = {"version": dr["plan"].version, "review_passed": dr["review"]["passed"],
                     "kept": len(dr["diff"]["kept"]), "removed": len(dr["diff"]["removed"]), "added": len(dr["diff"]["added"]),
                     "preempted": dr["diff"]["preempted"],
                     "decisions": [{"id": d.id, "team": d.team, "route": d.route, "people": d.people, "kept": d.id in kept_ids} for d in dr["plan"].decisions]}
        events = [{"at": r.received_at, "kind": "report", "id": r.id, "status": r.status, "text": r.text[:70]} for r in self.reports if r.id != "BASE"]
        events += [{"at": h["at"], "kind": "plan", "id": f"P{h['version']}"} for h in self.history]
        events += [{"at": a["at"], "kind": "approval", "id": a["state"]} for a in self.approval["history"] if a["state"] in ("approved", "revoked", "rejected")]
        events.sort(key=lambda e: (e["at"], e["kind"]))
        mode = self.extractor.name
        L = self.llm
        if mode == "gemini":
            gstate = "ok" if L["ok"] and not L["fallback"] and not L["failed"] else "degraded" if L["calls"] else "idle"
            gstatus = (f"Gemini live: {L['ok']} ok" + (f", {L['fallback']} fallback ({L['last_error']})" if L["fallback"] else "")) if L["ok"] else (f"Gemini unreachable ({L['last_error']}): deterministic rules in use" if L["calls"] else "Gemini configured, no call yet")
        else:
            gstate, gstatus = "off", ("Gemini not configured: deterministic rules (simulation)" if os.environ.get("LIFELINE_EXTRACTOR", "rules").lower() != "gemini" else "Gemini key missing: deterministic rules (simulation)")
        return {"meta": {"name": sc["name"], "city": sc["city"], "disclaimer": sc["disclaimer"], "now": self.now,
                         "phases": [{"id": p["id"], "title": p["title"], "done": i < self.phase_done} for i, p in enumerate(phases)],
                         "next": {"id": nxt["id"], "title": nxt["title"]} if nxt else None,
                         "extractor": {"mode": mode, "live": mode == "gemini", "fallback": self.fallback, "state": gstate, "status": gstatus, "stats": dict(L),
                                       "label": "Gemini with validation" if mode == "gemini" else "Deterministic rules (offline simulation, not a language model)"}},
                "draft": draft, "brief": self.current_brief(), "timeline": {"now": self.now, "events": events},
                "geo": {"nodes": [{"id": i, **{k: n[k] for k in ("type", "name", "x", "y")}} for i, n in sc["nodes"].items()], "roads": roads, "river": sc["river"]},
                "zones": zones, "shelters": shelters, "teams": teams,
                "reports": [r.to_dict() for r in self.reports if r.id != "BASE"][::-1],
                "plan": {"id": plan.id, "version": plan.version, "status": status, "decisions": decisions,
                         "unserved": [u.to_dict() for u in plan.unserved]} if plan else {"status": status, "decisions": [], "unserved": []},
                "impact": imp, "review": rv, "diff": self.diff, "approval": self.approval, "conflicts": conflicts,
                "trace": self.trace[-120:][::-1], "ledger": {"entries": self.ledger.entries[-60:][::-1], **self.ledger.verify()},
                "verify_queue": self.verification_queue(),
                "evidence": {e.id: {"subject": e.subject, "attr": e.attr, "value": e.value, "at": e.observed_at, "source_id": e.source_id,
                                    "source_class": e.source_class, "quote": e.quote, "report": e.report_id} for e in self.store.items},
                "stats": {"reports": len(self.reports) - 1, "evidence": len(self.store.items), "disputed": len(conflicts),
                          "free": sum(s["free"] for s in shelters), "teams_ok": sum(1 for t in teams if t["available"]), "teams": len(teams)}}
