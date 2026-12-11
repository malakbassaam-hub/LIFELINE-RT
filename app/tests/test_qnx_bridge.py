"""Unit tests for the QNX bridge logic that need no QNX and no C code."""
import os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lifeline import server, qnxrt
from lifeline.extract import RulesExtractor
from lifeline.pipeline import Session


class FakeRT(qnxrt.NullRT):
    available = True

    def __init__(self, entries):
        super().__init__()
        self.entries = entries

    def journal_load(self):
        return self.entries


def run_actions(actions):
    s = Session(extractor=RulesExtractor())
    log = []
    for path, body in actions:
        server.apply("POST", path, dict(body), s)
        log.append(("t", path, body, s.ledger.entries[-1]["hash"]))
    return s, log


ACTIONS = [("/api/step", {}), ("/api/step", {}), ("/api/step", {}),
           ("/api/control", {"kind": "road", "road": "R3", "status": "closed"}),
           ("/api/advance", {"minutes": 20}), ("/api/replan", {})]


class TestBridge(unittest.TestCase):
    def test_null_rt_is_inert(self):
        rt = qnxrt.NullRT()
        with rt.stage("/api/step"):
            pass
        rt.record("s", "/api/step", {}, "h")
        self.assertFalse(rt.status()["enabled"])
        self.assertEqual(rt.journal_load(), [])

    def test_load_without_env_is_null(self):
        os.environ.pop("LIFELINE_QNX", None)
        self.assertFalse(qnxrt.load().available)

    def test_missing_library_degrades_to_null(self):
        os.environ["LIFELINE_QNX"], os.environ["LIFELINE_QNX_LIB"] = "1", "/nonexistent/libllclient.so"
        try:
            rt = qnxrt.load()
            self.assertFalse(rt.available)
            self.assertIn("cannot load", rt.reason)
        finally:
            del os.environ["LIFELINE_QNX"], os.environ["LIFELINE_QNX_LIB"]

    def test_replay_reproduces_ledger_head_exactly(self):
        orig, log = run_actions([a for a in ACTIONS if a[0] != "/api/replan"][:5])
        entries = [("rt-test", p, b, h) for _, p, b, h in log]
        server.STORE.items.clear()
        server.RT = FakeRT(entries)
        try:
            rep = server.replay_journal()
        finally:
            server.RT = qnxrt.NullRT()
        self.assertTrue(rep["verified"], rep)
        sess, _ = server.STORE.get("rt-test")
        self.assertEqual(sess.ledger.entries[-1]["hash"], orig.ledger.entries[-1]["hash"])
        self.assertTrue(sess.ledger.verify()["ok"])

    def test_replay_detects_divergence(self):
        _, log = run_actions(ACTIONS[:3])
        entries = [("rt-bad", p, b, h) for _, p, b, h in log]
        entries[-1] = (entries[-1][0], entries[-1][1], entries[-1][2], "0" * 64)   # corrupted recorded head
        server.STORE.items.clear()
        server.RT = FakeRT(entries)
        try:
            rep = server.replay_journal()
        finally:
            server.RT = qnxrt.NullRT()
        self.assertFalse(rep["verified"])
        self.assertTrue(rep["mismatches"])

    def test_budgets_cover_every_mutating_endpoint(self):
        self.assertEqual(set(qnxrt.BUDGETS_US), qnxrt.MUTATING)


class FakeFaultRT(FakeRT):
    def __init__(self):
        super().__init__([])
        self.kills = []

    def kill(self, service):
        self.kills.append(service)
        return 0


class FaultHandler:
    def __init__(self, token=None):
        self.headers = {"X-Fault-Token": token} if token else {}
        self.code = None
        self.body = None

    def _send(self, code, body, ctype="application/json"):
        self.code, self.body = code, body


class TestFaultGate(unittest.TestCase):
    def setUp(self):
        self.old_rt = server.RT
        self.rt = FakeFaultRT()
        server.RT = self.rt
        server.FAULT_LAST.clear()
        os.environ["LIFELINE_QNX_FAULTS"], os.environ["LIFELINE_FAULT_TOKEN"] = "1", "good-token"

    def tearDown(self):
        server.RT = self.old_rt
        server.FAULT_LAST.clear()
        for k in ("LIFELINE_QNX_FAULTS", "LIFELINE_FAULT_TOKEN"):
            os.environ.pop(k, None)

    def fault(self, token, service="engine"):
        h = FaultHandler(token)
        server.Handler._fault(h, {"service": service})
        return h

    def test_wrong_token_is_rejected_and_sends_no_fault(self):
        h = self.fault("wrong-token")
        self.assertEqual(h.code, 403)
        self.assertEqual(self.rt.kills, [])

    def test_valid_fault_is_rate_limited_per_service(self):
        self.assertEqual(self.fault("good-token").code, 200)
        self.assertEqual(self.fault("good-token").code, 429)
        self.assertEqual(self.rt.kills, ["engine"])

    def test_unknown_service_is_rejected_before_fault(self):
        h = self.fault("good-token", "not-a-service")
        self.assertEqual(h.code, 400)
        self.assertEqual(self.rt.kills, [])


if __name__ == "__main__":
    unittest.main()
