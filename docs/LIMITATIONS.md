# Limitations and verification boundaries

**Genuine QNX verification is complete on QEMU TCG.** QNX SDP 8.0 `qcc` compiled all seven native artifacts, QNX 8.0 booted, the full stack ran, and evidence was collected on the target. `scripts/check_evidence.py evidence/qnx` prints `VERDICT: QNX VERIFIED`.

The verification is not a clean sweep: the RT jitter check is **WARN** under QEMU TCG (`ticks=438` vs required `>=900`, p99 2001 us, max 563671.4 us). This is a disclosed emulation and host-scheduling limitation. No PASS was fabricated.

## Measured on genuine QNX

- SCHED_FIFO priorities granted as root.
- Priority inheritance: p50 10.0 us, p99 20.0 us, 0 timeouts.
- Bounded `MsgSend`: 50 ms requested, 52.2 ms measured.
- Supervisor recovery: bus 3/3 average 88.0 ms; governor 3/3 average 74.1 ms.
- Full e2e 14/14: token gate, governor deadlines, journal, engine restart, exact replay, deterministic continuation, bus crash resync, second engine crash, watchdog hang recovery, and supervisor attribution. Engine back in 3305 ms; watchdog 3.76 s.
- `/dev/lifeline` resource manager present; ingest reached the engine.
- Live stack: bus, governor, resource manager, and engine all `up`.
- Live authenticated engine-hang recovery: watchdog detection, restart, journal replay, verified state reconstruction.
- Five-stage Codelab: all steps completed on QNX 8.0 x86_64. Latest transcript is `evidence/qnx/codelab.txt`.

## Live Gemini

The recorded production run used `gemini-3.5-flash-lite` and completed **15/15 live requests with zero fallbacks and zero failures**. The QNX Python runtime in this QEMU image could not complete the public TLS route, so the verified route used a host-side transport that injected the credential and forwarded the exact Gemini REST payloads. The guest received only a dummy key. This transport is a deployment workaround, not a model emulation.

The repository does not include an API key. Direct Gemini TLS from a different QNX image or network may work but was not tested here. The default extractor remains deterministic rules.

## Host-only evidence (HOST-MOCK, never QNX)

- 58 Python unit tests; 14/14 host e2e; 16/16 frontend smoke; full Playwright UI pass.
- `evidence/host/e2e_host_mock.json` is labelled `platform: HOST-MOCK`, `genuine_qnx: false`. It cannot satisfy the QNX gate.

## Known limitations and not-tested items

- Optional fixed-priority inversion case hangs under `_NTO_CHF_FIXED_PRIORITY` (`MsgSend` does not unblock despite a valid timeout). It is disabled by default; set `LL_TEST_FIXED` only for debugging.
- Browser acceptance against live QNX telemetry passed: 19/19 including all eight views and no page errors; `evidence/qnx/ui/`.
- Silent V2 preview exists at `media/LIFELINE_RT_QNX_recovery_preview_v2.mp4`; the approved V2 visual style is reflected in the production recording set.
- 28/28 raw production clips passed recording QA. The raw clips are archived separately from this repository; see `docs/CLIP_INDEX.md`.
- The Python engine is not hard real-time; budgets detect overruns, they do not pre-empt work.
- Replay is exact only for the deterministic extractor.
- The journal lives in `ll_bus` RAM: it survives engine crashes, not power loss. The engine mirror covers bus crashes; a simultaneous bus and engine crash loses it.
- VirtualBox QNX boot stalls at IPL; QEMU WHPX fails the LAPIC timer. QEMU TCG is the only working runtime here and is slower than real hardware.
- Raspberry Pi 5 was not tested. Do not claim Pi validation until measured.
- `scripts/build_qnx.sh` is not reliable under MSYS2/make on the recorded host; use `make qnx` from a QNX SDP shell or the direct `qcc` commands.
- Fault-injection endpoints are off unless started with `-F` and `LIFELINE_FAULT_TOKEN`; the UI never persists a default token.
- Synthetic data, decision support only; no dispatch; no claims about lives saved.
- Final edited film, narration, external cinematic footage, music, public upload, and Devpost submission are owner-handled and were not performed here.
