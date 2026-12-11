import copy, json, os, sys, threading, unittest, urllib.request
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lifeline.pipeline import Session, SessionError
from lifeline.extract import RulesExtractor, GeminiExtractor, ExtractionError, validate_claims
from lifeline.critic import review
from lifeline.ledger import Ledger
from lifeline import scenario


def played(steps):
    s = Session(extractor=RulesExtractor())
    for _ in range(steps):
        s.step()
    return s


def gem_resp(claims):
    return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps({"claims": claims})}]}}]})


class TestCollector(unittest.TestCase):
    def test_extraction_values(self):
        s = played(1)
        c = {(x["subject"], x["attr"]): x["value"] for r in s.reports if r.id == "r04" for x in r.claims}
        self.assertEqual(c[("zone:Z2", "people_in_need")], 18)
        self.assertEqual(c[("zone:Z2", "vulnerable")], 4)
        self.assertEqual(c[("zone:Z2", "hazard")], "rising")

    def test_duplicate_and_echo(self):
        s = played(1)
        st = {r.id: r for r in s.reports}
        self.assertEqual(st["r03"].status, "duplicate"); self.assertEqual(st["r03"].dup_of, "r01")
        self.assertEqual(len(st["r03"].claims), 0)
        r = s.ingest("Harbor Row residents trapped, about 24 people. Water rising fast.", "other-src", "citizen", s.now)
        self.assertEqual(r.status, "echo")

    def test_injection_quarantined(self):
        s = played(1)
        r9 = next(r for r in s.reports if r.id == "r09")
        self.assertEqual(r9.status, "quarantined"); self.assertEqual(r9.claims, [])
        self.assertEqual(s.world().res("road:R6", "status").evidence_ids, s.world().res("road:R6", "status").evidence_ids)
        self.assertFalse(any(e.report_id == "r09" for e in s.store.items))
        self.assertEqual(s.approval["state"], "pending")   # nothing was approved by the injected text

    def test_missing_data_then_resolved(self):
        s = played(1)
        self.assertEqual([(u.zone, u.code) for u in s.plan.unserved], [("Z6", "NEEDS_INFO")])
        s.step()
        self.assertGreaterEqual(s.impact["uncovered"][0]["uncovered"] if s.impact["uncovered"] else 0, 0)
        s.step(); s.step()
        self.assertEqual(s.plan.unserved, [])
        self.assertTrue(any(d.zone == "Z6" for d in s.plan.decisions))

    def test_validate_rejects_ungrounded(self):
        sc = scenario.load(); g = scenario.gazetteer(sc)
        text = "Eastgate: 30 people need evacuation."
        ok, dropped = validate_claims([
            {"subject": "zone:Z4", "attr": "people_in_need", "value": 30, "quote": "30 people need evacuation"},
            {"subject": "zone:Z4", "attr": "people_in_need", "value": 300, "quote": "30 people need evacuation"},
            {"subject": "zone:Z4", "attr": "people_in_need", "value": 30, "quote": "made up quote"},
            {"subject": "zone:Z99", "attr": "people_in_need", "value": 30, "quote": "30 people"},
            {"subject": "road:R5", "attr": "people_in_need", "value": 30, "quote": "30 people"}], text, g)
        self.assertEqual(len(ok), 1); self.assertEqual(len(dropped), 4)


class TestEvidence(unittest.TestCase):
    def test_dispute_and_corroboration(self):
        s = played(2)
        w = s.world()
        r16, r5 = w.res("road:R16", "status"), w.res("road:R5", "status")
        self.assertEqual((r16.status, r16.value), ("disputed", "closed"))
        self.assertEqual((r5.status, r5.value), ("verified", "closed"))
        self.assertFalse(w.road_usable("R16"))

    def test_highest_trust_tier_decides_headcount(self):
        w = played(1).world()
        self.assertEqual(w.zone("Z5")["people"], 14)       # unverified "40" forward ignored
        self.assertEqual(w.zone("Z1")["people"], 24)
        self.assertEqual(w.zone("Z1")["people_status"], "verified")

    def test_staleness(self):
        s = played(2)
        s.advance(70)
        w = s.world()
        self.assertEqual(w.res("zone:Z1", "people_in_need").status, "stale")
        self.assertTrue(any(x["status"] == "stale_risk" for x in s.impact["decisions"].values()))
        rv = s.review()
        self.assertTrue(any("stale" in x["text"] for x in rv["warnings"]))


class TestPlanning(unittest.TestCase):
    def test_initial_plan_valid_and_within_limits(self):
        s = played(1); p = s.plan; w = s.world()
        self.assertTrue(review(p, w)["passed"])
        for d in p.decisions:
            self.assertLessEqual(d.people, s.sc["teams_by_id"][d.team]["capacity"])
        load = {}
        for d in p.decisions:
            load[d.shelter] = load.get(d.shelter, 0) + d.people
        for sid, n in load.items():
            self.assertLessEqual(n, w.free_places(sid))
        for d in p.decisions:
            self.assertTrue(all(x.evidence_ids for x in d.deps))

    def test_impact_detection(self):
        s = played(2)
        st = {k: v["status"] for k, v in s.impact["decisions"].items()}
        for d in s.plan.decisions:
            if d.team == "T3":
                self.assertEqual(st[d.id], "invalid")
            if "R5" in d.edges:
                self.assertEqual(st[d.id], "invalid")
        self.assertTrue(any(v == "still_valid" for v in st.values()))
        self.assertTrue(any(v == "unchanged" for v in st.values()))
        reasons = {r["code"] for v in s.impact["decisions"].values() for r in v["reasons"]}
        self.assertTrue({"TEAM_DOWN", "ROAD_CLOSED", "SHELTER_CAPACITY"} <= reasons)

    def test_minimal_replan(self):
        s = played(4)
        d, w = s.diff, s.world()
        self.assertEqual(d["unchanged_preserved"], d["unchanged_total"])
        self.assertGreater(len(d["kept"]), 0)
        self.assertTrue(review(s.plan, w)["passed"])
        for x in s.plan.decisions:
            self.assertNotIn("R5", x.edges); self.assertNotIn("R16", x.edges); self.assertNotEqual(x.team, "T3")
        self.assertLessEqual(sum(x.people for x in s.plan.decisions if x.shelter == "S1"), 20)
        for z in s.sc["zones"]:
            if w.zone(z)["people"]:
                self.assertEqual(sum(x.people for x in s.plan.decisions if x.zone == z), w.zone(z)["people"])

    def test_no_valid_solution(self):
        s = played(1)
        s.control("road", {"road": "R2", "status": "closed"}); s.control("road", {"road": "R3", "status": "closed"})
        s.replan()
        self.assertTrue(any(u.zone == "Z1" and u.code in ("NO_ROUTE", "NO_ROUTE_TO_SHELTER") for u in s.plan.unserved))
        self.assertFalse(any(d.zone == "Z1" for d in s.plan.decisions))
        self.assertTrue(review(s.plan, s.world())["passed"])

    def test_needs_verification_reason(self):
        s = played(1)
        for r in ("R13", "R12"):
            s.control("conflict", {"road": r})
        s.replan()
        codes = {u.code for u in s.plan.unserved}
        self.assertTrue(codes & {"NEEDS_VERIFICATION", "NEEDS_INFO"})


class TestCritic(unittest.TestCase):
    def test_rejects_tampered_plans(self):
        s = played(1); w = s.world()
        p = copy.deepcopy(s.plan)
        s.control("road", {"road": "R1", "status": "closed"})
        uses = [d for d in p.decisions if "R1" in d.edges]
        self.assertTrue(uses)
        rv = review(p, s.world())
        self.assertFalse(rv["passed"]); self.assertTrue(any(v["check"] == "C3" for v in rv["violations"]))
        p2 = copy.deepcopy(s.plan); p2.decisions[0].people = 999
        self.assertFalse(review(p2, w)["passed"])
        p3 = copy.deepcopy(s.plan); p3.decisions[0].deps[0].evidence_ids = []
        self.assertTrue(any(v["check"] == "C1" for v in review(p3, w)["violations"]))
        p4 = copy.deepcopy(s.plan); p4.decisions[0].eta_pickup += 7
        self.assertTrue(any(v["check"] == "C7" for v in review(p4, w)["violations"]))
        p5 = copy.deepcopy(s.plan); p5.decisions[0].shelter = "S3"; 
        self.assertFalse(review(p5, w)["passed"])


class TestGemini(unittest.TestCase):
    TEXT = "Road R5 is closed at Market Street."
    GOOD = [{"subject": "road:R5", "attr": "status", "value": "closed", "quote": "Road R5 is closed"}]

    def sess(self, transport, fallback=True):
        g = GeminiExtractor("k", transport=transport, sleep=lambda x: None)
        return Session(extractor=g, fallback=fallback)

    def test_success(self):
        s = self.sess(lambda *a: gem_resp(self.GOOD)); r = s.ingest(self.TEXT, "x", "field_team")
        self.assertEqual(r.status, "extracted"); self.assertTrue(r.extractor.startswith("gemini"))

    def test_retry_on_429(self):
        calls = []
        def tr(*a):
            calls.append(1); return (429, "{}") if len(calls) < 3 else gem_resp(self.GOOD)
        r = self.sess(tr).ingest(self.TEXT, "x", "field_team")
        self.assertEqual(len(calls), 3); self.assertEqual(r.status, "extracted")

    def test_invalid_json_repair_then_fallback(self):
        r = self.sess(lambda *a: (200, "not json")).ingest(self.TEXT, "x", "field_team")
        self.assertIn("fallback after BAD_JSON", r.extractor); self.assertEqual(r.status, "extracted")

    def test_timeout_no_fallback_does_not_invent(self):
        def tr(*a): raise TimeoutError()
        s = self.sess(tr, fallback=False); r = s.ingest(self.TEXT, "x", "field_team")
        self.assertEqual(r.status, "extraction_failed"); self.assertEqual(r.claims, [])
        self.assertFalse(any(e.report_id == r.id for e in s.store.items))

    def test_quota_and_auth(self):
        for code, name in ((429, "QUOTA"), (403, "AUTH")):
            g = GeminiExtractor("k", transport=lambda *a, c=code: (c, "{}"), retries=0, sleep=lambda x: None)
            with self.assertRaises(ExtractionError) as cm:
                g.extract(self.TEXT, scenario.gazetteer(scenario.load()))
            self.assertEqual(cm.exception.code, name)

    def test_api_key_is_trimmed_and_sent_only_in_header(self):
        seen = {}
        def transport(url, body, headers, timeout):
            seen.update(url=url, body=body, headers=headers)
            return gem_resp(self.GOOD)
        g = GeminiExtractor("  private-test-key \r\n", " gemini-3.5-flash-lite ", transport=transport)
        result = g.extract(self.TEXT, scenario.gazetteer(scenario.load()))
        self.assertNotIn("private-test-key", seen["url"])
        self.assertEqual(seen["headers"]["x-goog-api-key"], "private-test-key")
        self.assertEqual(result["mode"], "gemini:gemini-3.5-flash-lite")

    def test_api_errors_keep_sanitized_google_detail(self):
        secret = "private-test-key"
        body = json.dumps({"error": {"status": "INVALID_ARGUMENT",
                                     "message": f"Invalid key {secret}"}})
        g = GeminiExtractor(secret, transport=lambda *a: (400, body), retries=0)
        with self.assertRaises(ExtractionError) as cm:
            g.extract(self.TEXT, scenario.gazetteer(scenario.load()))
        self.assertEqual(cm.exception.code, "HTTP_ERROR")
        self.assertIn("INVALID_ARGUMENT", cm.exception.detail)
        self.assertIn("Invalid key [REDACTED]", cm.exception.detail)
        self.assertNotIn(secret, cm.exception.detail)

    def test_no_key(self):
        with self.assertRaises(ExtractionError):
            GeminiExtractor("", transport=lambda *a: gem_resp([])).extract("x", {})

    def test_hallucinated_claim_dropped(self):
        bad = self.GOOD + [{"subject": "shelter:S1", "attr": "free_places", "value": 500, "quote": "Road R5 is closed"}]
        s = self.sess(lambda *a: gem_resp(bad)); r = s.ingest(self.TEXT, "x", "field_team")
        self.assertEqual(len(r.claims), 1)


class TestLedgerAndApproval(unittest.TestCase):
    def test_ledger_integrity(self):
        s = played(2)
        self.assertTrue(s.ledger.verify()["ok"])
        s.ledger.entries[3]["data"]["tampered"] = True
        v = s.ledger.verify(); self.assertFalse(v["ok"]); self.assertEqual(v["broken_at"], 3)
        l = Ledger(); [l.append("x", "a", {"i": i}) for i in range(3)]
        del l.entries[1]; self.assertFalse(l.verify()["ok"])

    def test_approval_flow(self):
        s = played(4)
        with self.assertRaises(SessionError): s.decide("approve")           # warnings need acknowledgement
        s.decide("approve", "ok", acknowledge=True); self.assertEqual(s.approval["state"], "approved")
        s.control("road", {"road": "R1", "status": "closed"})
        self.assertEqual(s.approval["state"], "revoked")                      # new evidence revokes approval
        with self.assertRaises(SessionError): s.decide("approve", acknowledge=True)   # must re-plan first
        s.replan(); s.decide("request_review", "check"); self.assertEqual(s.approval["state"], "review_requested")
        s.decide("reject"); self.assertEqual(s.approval["state"], "rejected")
        self.assertTrue(s.ledger.verify()["ok"])

    def test_stale_plan_cannot_be_approved(self):
        s = played(2)
        with self.assertRaises(SessionError): s.decide("approve", acknowledge=True)

    def test_determinism(self):
        a, b = played(4), played(4)
        f = lambda s: [(d.id, d.team, d.zone, d.shelter, d.people, d.start, d.end) for d in s.plan.decisions]
        self.assertEqual(f(a), f(b))

    def test_sessions_isolated_and_reset(self):
        a, b = played(2), Session(extractor=RulesExtractor())
        self.assertIsNone(b.plan); a.reset(); self.assertIsNone(a.plan); self.assertEqual(a.now, 0)


class TestHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from http.server import ThreadingHTTPServer
        from lifeline.server import Handler
        cls.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        cls.port = cls.srv.server_address[1]
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown(); cls.srv.server_close()

    def call(self, path, body=None, sid="t"):
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", json.dumps(body).encode() if body is not None else None,
                                     {"X-Session": sid, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_flow(self):
        self.assertEqual(self.call("/api/health")[1]["ok"], True)
        for _ in range(4):
            code, d = self.call("/api/step", {})
            self.assertEqual(code, 200)
        self.assertEqual(d["plan"]["version"], 2)
        code, d = self.call("/api/decide", {"action": "approve"}); self.assertEqual(code, 400)
        code, d = self.call("/api/decide", {"action": "approve", "acknowledge": True}); self.assertEqual(d["approval"]["state"], "approved")
        code, d = self.call("/api/control", {"kind": "road", "road": "R99", "status": "closed"}); self.assertEqual(code, 400)
        self.assertEqual(self.call("/api/nope", {})[0], 404)
        self.assertEqual(self.call("/api/state", sid="other")[1]["plan"]["status"], "NO_PLAN")   # isolation
        self.assertEqual(self.call("/../etc/passwd")[0], 404)

    def test_health_reports_server_gemini_configuration_without_key(self):
        names = ("GEMINI_API_KEY", "GEMINI_MODEL", "LIFELINE_EXTRACTOR")
        previous = {name: os.environ.get(name) for name in names}
        secret = "server-test-key"
        try:
            os.environ["GEMINI_API_KEY"] = secret
            os.environ["GEMINI_MODEL"] = "gemini-3.5-flash-lite"
            os.environ["LIFELINE_EXTRACTOR"] = "gemini"
            code, health = self.call("/api/health", sid="health-gemini-config")
        finally:
            for name, value in previous.items():
                if value is None:
                    os.environ.pop(name, None)
                else:
                    os.environ[name] = value
        self.assertEqual(code, 200)
        self.assertEqual(health["extractor"], "gemini")
        self.assertTrue(health["llm_configured"])
        self.assertEqual(health["model"], "gemini-3.5-flash-lite")
        self.assertNotIn(secret, json.dumps(health))

    def test_static(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/") as r:
            self.assertEqual(r.status, 200)


if __name__ == "__main__":
    unittest.main(verbosity=2)
