import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lifeline.pipeline import Session
from lifeline.extract import RulesExtractor, GeminiExtractor
from lifeline import briefing as brf
import json


def played(n):
    s = Session(extractor=RulesExtractor())
    for _ in range(n):
        s.step()
    return s


class TestClaimVerification(unittest.TestCase):
    def test_fact_with_wrong_value_is_dropped(self):
        s = played(2); facts = brf.build_facts(s)
        r5 = next(f for f in facts if f.get("claim") and f["claim"]["subject"] == "road:R5")
        ok, bad = brf.verify_facts(s, facts); self.assertIn(r5["id"], {f["id"] for f in ok}); self.assertEqual(bad, [])
        forged = dict(r5, claim=dict(r5["claim"], after="open"))          # says open, evidence says closed
        ok2, bad2 = brf.verify_facts(s, [forged]); self.assertEqual(ok2, []); self.assertIn("does not state", bad2[0]["why"])
        fake_ev = dict(r5, evidence_ids=["E999"]); self.assertIn("unknown evidence", brf.verify_facts(s, [fake_ev])[1][0]["why"])
        wrong_subject = dict(r5, evidence_ids=[e for e in s.store.items if e.subject == "team:T3"][0:1] and [s.store.items[0].id])
        self.assertEqual(brf.verify_facts(s, [wrong_subject])[0], [])

    def test_status_word_flip_is_rejected(self):
        facts = [{"id": "F1", "text": "Road R5 changed from open to closed (verified), affecting M9.", "evidence_ids": [], "decisions": [], "claim": None}]
        ok, dr = brf.validate([{"text": "Road R5 is open, affecting M9.", "facts": ["F1"]}], facts)
        ok, dr = brf.validate([{"text": "Road R5 is disputed, affecting M9.", "facts": ["F1"]}], facts)
        self.assertEqual(ok, []); self.assertIn("status word", dr[0]["why"])
        ok, dr = brf.validate([{"text": "Road R5 is now closed, affecting M9.", "facts": ["F1"]}], facts); self.assertEqual(len(ok), 1)

    def test_briefing_uses_only_verified_facts(self):
        s = played(2)
        orig = brf.build_facts
        def forged(sess):
            f = orig(sess)
            for x in f:
                if x.get("claim") and x["claim"]["subject"] == "road:R5":
                    x["claim"]["after"] = "open"
            return f
        brf.build_facts = forged
        try:
            b = brf.write(s, False)
        finally:
            brf.build_facts = orig
        self.assertTrue(b["facts_dropped"]); self.assertFalse(any("Market Street" in f["text"] and "closed" in f["text"] for f in b["facts"]))


class TestGeminiStatus(unittest.TestCase):
    def test_unreachable_gemini_degrades_visibly_and_scenario_completes(self):
        os.environ["GEMINI_ENDPOINT"] = "http://127.0.0.1:9/{model}"       # nothing listens: instant connection refused
        try:
            s = Session(extractor=GeminiExtractor("fake-key", timeout=2, sleep=lambda x: None))
            for _ in range(5):
                s.step()
            ex = s.snapshot()["meta"]["extractor"]
        finally:
            del os.environ["GEMINI_ENDPOINT"]
        self.assertEqual(s.plan.version, 2); self.assertGreater(ex["stats"]["fallback"], 5)
        self.assertEqual(ex["state"], "degraded"); self.assertIn("unreachable", ex["status"])
        self.assertTrue(all("fallback" in r.extractor for r in s.reports if r.status == "extracted" and r.id != "BASE"))

    def test_status_when_not_configured(self):
        ex = played(1).snapshot()["meta"]["extractor"]; self.assertEqual(ex["state"], "off"); self.assertIn("not configured", ex["status"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
