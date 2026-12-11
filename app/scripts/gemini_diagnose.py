#!/usr/bin/env python3
"""List models available to GEMINI_API_KEY (header auth) and check the selected model.

This only calls ListModels. It tells you which name to use; run gemini_live_test.py to prove a real
generateContent call works. The key never appears in the URL or output.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from lifeline.extract.gemini import (GeminiExtractor, ExtractionError, normalize_model,
                                     PREFERRED)


def main() -> int:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key:
        print("BLOCKED: GEMINI_API_KEY is not set")
        return 2
    model = normalize_model(os.environ.get("GEMINI_MODEL", "")) or "gemini-3.5-flash-lite"
    extractor = GeminiExtractor(api_key=key, model=model)
    try:
        models = extractor.list_models()
    except ExtractionError as error:
        detail = str(error.detail).replace(key, "[REDACTED]")[:300]
        print(f"BLOCKED at ListModels: {error.code}: {detail}")
        return 1

    supported = {m["name"] for m in models if "generateContent" in m["methods"]}
    print(f"ListModels OK; {len(models)} model(s) listed, {len(supported)} support generateContent.")
    if model in supported:
        print(f"Selected model is available for generateContent: {model}")
        return 0
    print(f"Selected model is NOT available for generateContent: {model}")
    for candidate in PREFERRED + sorted(supported):
        if candidate in supported:
            print(f"Use instead (set GEMINI_MODEL): {candidate}")
            return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
