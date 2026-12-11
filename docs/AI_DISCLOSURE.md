# AI disclosure

This QNX edition (native C layer, Python bridge, Resilience Center, tests, scripts, documentation, Codelab, and production tooling) was drafted with Claude (Anthropic) under the author's direction, working from the supplied LIFELINE package and public QNX hackathon rules. The author reviewed, built, measured, and verified the result on genuine QNX 8.0.

The product also includes an optional Gemini extractor. The recorded production run used `gemini-3.5-flash-lite` and completed 15/15 live requests with zero fallbacks and zero failures through a host-side credential transport. The repository contains no API key.

AI output is treated as untrusted input. Gemini may only propose claims; every claim is validated against grounded quotes and allowed subjects/attributes before it can affect a plan. The default extractor is deterministic rules. The independent critic and human approval remain mandatory.

The author is responsible for the repository, evidence, claims, and any future submission.
