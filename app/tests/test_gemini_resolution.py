"""Gemini model/route resolution tests against a local fake of the official REST API.

These exercise the real urllib transport (not an injected stub): URL shape, header auth, model-id
normalization, and the 404 -> ListModels -> generateContent-capable model recovery path.
"""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from lifeline import scenario
from lifeline.extract import GeminiExtractor, ExtractionError

GOOD_CLAIMS = {"claims": [{"subject": "road:R5", "attr": "status", "value": "closed",
                           "quote": "Road R5 is closed"}]}


class FakeGemini(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.server.seen.append(("GET", self.path, dict(self.headers)))
        if self.path.split("?")[0].endswith("/models"):
            self._send(200, {"models": [
                {"name": "models/gemini-3.5-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/text-embedding-004", "supportedGenerationMethods": ["embedContent"]},
            ]})
            return
        self._send(404, {"error": {"status": "NOT_FOUND", "message": "no such path"}})

    def do_POST(self):
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append(("POST", self.path, dict(self.headers)))
        if "models/" not in self.path or ":generateContent" not in self.path:
            self._send(404, {"error": {"status": "NOT_FOUND", "message": "bad path"}})
            return
        model = self.path.split("/models/", 1)[1].split(":generateContent", 1)[0]
        if "models/" in model or model != "gemini-3.5-flash":
            self._send(404, {"error": {"status": "NOT_FOUND", "message":
                f"models/{model} is not found for API version v1beta, or is not supported for generateContent."}})
            return
        self._send(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD_CLAIMS)}]}}]})


class TestGeminiResolution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeGemini)
        cls.server.seen = []
        cls.port = cls.server.server_address[1]
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.saved = {k: os.environ.get(k) for k in ("GEMINI_ENDPOINT", "GEMINI_MODELS_URL")}
        os.environ["GEMINI_ENDPOINT"] = f"http://127.0.0.1:{cls.port}/v1beta/models/{{model}}:generateContent"
        os.environ["GEMINI_MODELS_URL"] = f"http://127.0.0.1:{cls.port}/v1beta/models?pageSize=1000"

    @classmethod
    def tearDownClass(cls):
        for key, value in cls.saved.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.server.seen.clear()

    def test_prefix_is_stripped_and_single_models_segment_used(self):
        g = GeminiExtractor(api_key="test-key", model="models/gemini-3.5-flash-lite")
        self.assertEqual(g.model, "gemini-3.5-flash-lite")   # normalized before any request
        g.list_models()
        self.assertFalse(any("models/models/" in path for _, path, _ in self.server.seen))

    def test_404_resolves_a_generateContent_capable_model_and_sends_key_only_in_header(self):
        g = GeminiExtractor(api_key="test-key", model="models/gemini-3.5-flash-lite")
        result = g.extract("Road R5 is closed", scenario.gazetteer(scenario.load()))
        self.assertEqual(g.model, "gemini-3.5-flash")
        self.assertEqual(result["mode"], "gemini:gemini-3.5-flash")
        self.assertEqual(result["claims"][0]["subject"], "road:R5")
        self.assertTrue(any(m == "GET" for m, _, _ in self.server.seen))   # ListModels was consulted
        posts = [{k.lower(): v for k, v in headers.items()} for m, _, headers in self.server.seen if m == "POST"]
        self.assertTrue(posts)
        self.assertTrue(all(headers.get("x-goog-api-key") == "test-key" for headers in posts))
        self.assertFalse(any("test-key" in path for _, path, _ in self.server.seen))

    def test_no_generateContent_model_raises_cleanly(self):
        g = GeminiExtractor(api_key="test-key", model="gemini-missing", list_transport=lambda url, headers, timeout:
                            (200, json.dumps({"models": [{"name": "models/text-embedding-004",
                                                           "supportedGenerationMethods": ["embedContent"]}]})))
        with self.assertRaises(ExtractionError) as ctx:
            g.extract("Road R5 is closed", scenario.gazetteer(scenario.load()))
        self.assertIn(ctx.exception.code, ("HTTP_ERROR", "NO_MODEL"))


if __name__ == "__main__":
    unittest.main()
