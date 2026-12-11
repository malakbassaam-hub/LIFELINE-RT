import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lifeline.pipeline import Session
from lifeline.extract import RulesExtractor, GeminiExtractor
from lifeline import briefing as brf
from lifeline.critic import review
from lifeline.planner import IdGen
from lifeline.replan import replan, sla_overrun


def played(n, extractor=None):
    s = Session(extractor=extractor or RulesExtractor())
    for _ in range(n):
        s.step()
    return s


def resp(obj):
    return 200, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]})


class TestBriefing(unittest.TestCase):
    def test_template_cites_real_facts_and_evidence(self):
        s = played(2); b = s.current_brief()
        self.assertEqual(b["mode"], "template")
        ids = {f["id"] for f in b["facts"]}
        for st in b["sentences"]:
            self.assertTrue(st["facts"] and set(st["facts"]) <= ids)
            for e in st["evidence_ids"]:
                self.assertIsNotNone(s.store.get(e))
        self.assertTrue(any("R5" in st["text"] for st in b["sentences"]))

    def gem(self, out):
        g = GeminiExtractor("k", transport=lambda *a: out, sleep=lambda x: None)
        s = played(2, g)       # extractor fallback not needed: bad extraction output falls back to rules
        return s

    def test_valid_gemini_briefing_accepted(self):
        s = played(2); facts = brf.build_facts(s)
        good = {"sentences": [{"text": "New evidence affects 6 of 12 decisions.", "facts": ["F2"]},
                              {"text": "Plan P1 has 12 missions covering 98 of 114 reported people.", "facts": ["F1"]}]}
        s.extractor = GeminiExtractor("k", transport=lambda *a: resp(good), sleep=lambda x: None)
        b = s.briefing(True)
        self.assertTrue(b["mode"].startswith("gemini")); self.assertEqual(len(b["sentences"]), 2)

    def test_hallucinated_sentences_dropped_and_fallback(self):
        s = played(2)
        bad = {"sentences": [{"text": "Road R9 will flood 300 people tonight.", "facts": ["F2"]},
                             {"text": "Everything is fine.", "facts": ["F99"]},
                             {"text": "New evidence affects 6 of 12 decisions.", "facts": ["F2"]}]}
        s.extractor = GeminiExtractor("k", transport=lambda *a: resp(bad), sleep=lambda x: None)
        b = s.briefing(True)
        self.assertEqual(b["mode"], "template"); self.assertEqual(len(b["dropped"]), 2)   # only 1 valid sentence -> not enough -> template

    def test_validate_function(self):
        facts = [{"id": "F1", "text": "Road R5 is closed; M3 affected.", "evidence_ids": ["E001"], "decisions": []}]
        ok, dr = brf.validate([{"text": "R5 is closed.", "facts": ["F1"]}, {"text": "R6 is closed.", "facts": ["F1"]},
                               {"text": "See http://x.y", "facts": ["F1"]}, {"text": "No cite", "facts": []}], facts)
        self.assertEqual(len(ok), 1); self.assertEqual(len(dr), 3); self.assertEqual(ok[0]["evidence_ids"], ["E001"])

    def test_gemini_failures_fall_back_labelled(self):
        s = played(2)
        def boom(*a): raise TimeoutError()
        s.extractor = GeminiExtractor("k", transport=boom, sleep=lambda x: None)
        b = s.briefing(True); self.assertEqual(b["mode"], "template"); self.assertIn("TIMEOUT", b["note"])
        s.extractor = GeminiExtractor("k", transport=lambda *a: (200, "garbage"), sleep=lambda x: None)
        self.assertIn("BAD_JSON", s.briefing(True)["note"])
        s.extractor = RulesExtractor()
        self.assertIn("not configured", s.briefing(True)["note"])


class TestAutonomyAndPriority(unittest.TestCase):
    def test_draft_prepared_checked_and_applied(self):
        s = played(2)
        self.assertIsNotNone(s.draft); self.assertTrue(s.draft["review"]["passed"])
        self.assertEqual(s.plan.version, 1)                      # draft is NOT applied by itself
        ids = [(d.id, d.team, d.zone, d.shelter, d.people) for d in s.draft["plan"].decisions]
        s.step(); s.step()
        self.assertEqual([(d.id, d.team, d.zone, d.shelter, d.people) for d in s.plan.decisions], ids)
        self.assertIsNone(s.draft)

    def test_stale_draft_recomputed_after_new_evidence(self):
        s = played(2)
        before = len(s.draft["plan"].decisions)
        s.control("road", {"road": "R1", "status": "closed"})
        self.assertEqual(s.draft["evidence_n"], len(s.store.items))
        s.replan(); self.assertTrue(review(s.plan, s.world())["passed"])
        self.assertFalse(any("R1" in d.edges for d in s.plan.decisions))

    def test_priority_insertion_reduces_high_priority_delay(self):
        s = played(2); w = s.world()
        a, _ = replan(s.plan, s.impact, w, IdGen(s.idgen.n), 2, "A", preempt=False)
        b, diff = replan(s.plan, s.impact, w, IdGen(s.idgen.n), 2, "B", preempt=True)
        self.assertGreaterEqual(diff["preempted"], 1)
        self.assertLess(sla_overrun(b, 1), sla_overrun(a, 1))
        self.assertTrue(review(b, w)["passed"] and review(a, w)["passed"])
        self.assertTrue(any(r["preempted"] and "higher-priority" in r["reasons"][0]["text"] for r in diff["removed"]))


class TestHistory(unittest.TestCase):
    def test_as_of_reconstructs_past_state(self):
        s = played(4)
        r5 = lambda t: next(r for r in s.as_of(t)["roads"] if r["id"] == "R5")
        self.assertEqual(r5(40)["value"], "open"); self.assertEqual(r5(50)["value"], "closed")
        self.assertIsNone(s.as_of(5)["plan_version"]); self.assertEqual(s.as_of(30)["plan_version"], 1); self.assertEqual(s.as_of(57)["plan_version"], 2)
        self.assertEqual(s.as_of(30)["decisions"][0]["id"], "M1")
        ev = s.snapshot()["timeline"]["events"]
        self.assertTrue(any(e["kind"] == "plan" for e in ev) and any(e["kind"] == "report" for e in ev))


class TestHTTPv2(unittest.TestCase):
    def test_endpoints(self):
        import threading, urllib.request
        from http.server import ThreadingHTTPServer
        from lifeline.server import Handler
        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler); threading.Thread(target=srv.serve_forever, daemon=True).start()
        def call(p, b=None):
            req = urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}{p}", json.dumps(b).encode() if b is not None else None, {"X-Session": "v2"})
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        for _ in range(2): d = call("/api/step", {})
        self.assertTrue(d["draft"]["review_passed"]); self.assertEqual(d["brief"]["mode"], "template")
        self.assertIn("R5", json.dumps(call("/api/asof", {"t": 50})["roads"]))
        self.assertEqual(call("/api/briefing", {"llm": True})["brief"]["mode"], "template")
        srv.shutdown(); srv.server_close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
