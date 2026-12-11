# Devpost submission text (fill the bracketed items after verification)

**Category:** Robotics & Medical (real-time applications where timing, safety, or reliability is critical)
**QNX version / target / toolchain:** QNX 8.0 / QEMU TCG x86_64 / QNX SDP 8.0 `qcc -Vgcc_ntox86_64`
**Codelab URL (bonus):** https://github.com/malakbassaam-hub/LIFELINE-RT/blob/main/codelab/README.md
**How the project was significantly updated during the submission period:** LIFELINE existed as a prototype before the submission period. This submission adds a new QNX-native layer (C services, Python bridge, resource manager, supervisor, verified recovery, tests, and a five-stage Codelab), a new Resilience Center view, a QNX execution evidence set, 28 verified production recordings, and a new independent repository. Owner to add the exact original first-commit date before submitting.

## Inspiration / problem
In a flood, conflicting field reports arrive faster than people can reconcile them. LIFELINE keeps plans valid against changing evidence, with a person approving. A tool like that must stay responsive and must not lose its decision record when something crashes.

## What it does
LIFELINE turns conflicting flood reports into an evidence-cited response plan, keeps that plan valid as conditions change, and requires human approval before anything is treated as actionable. The city and data are synthetic; the QNX layer is real. On QNX it adds: deadline governor, isolated journal bus, supervisor with measured recovery, `/dev/lifeline` resource manager, and verified crash recovery (replayed ledger head must equal the pre-crash head).

## How we built it on QNX (files that prove the connection)
- `qnx/src/ll_governor.c` - `name_attach`, `timer_create`+`SIGEV_PULSE`, `MsgSendPulse`, SCHED_FIFO, `mlockall`
- `qnx/src/ll_bus.c` - multi-threaded `MsgReceive` pool, priority inheritance, `PTHREAD_PRIO_INHERIT` mutex
- `qnx/src/ll_supervisor.c` - process isolation, reaper-thread -> pulse, restart back-off, recovery timing
- `qnx/src/ll_rm.c` + `ll_rm_core.c` - resource manager `/dev/lifeline/{status,journal,ingest}`
- `qnx/src/ll_client.c` - `TimerTimeout` bounded IPC, reconnect after service restart
- `qnx/src/llrt_util.c` - `procmgr_ability` privilege dropping
- `qnx/src/ll_selftest.c` - measured experiments -> `evidence/qnx/qnx_evidence.json`
- `app/lifeline/qnxrt.py`, `app/lifeline/server.py` - engine bridge, journal replay with ledger-head verification
**Evidence on QNX:** `VERDICT: QNX VERIFIED`; 14/14 e2e; priority inheritance p99 20 us, 0 timeouts; bounded `MsgSend` 52.2 ms; bus recovery 3/3 avg 88.0 ms; governor recovery 3/3 avg 74.1 ms; engine back in 3305 ms; watchdog 3.76 s. Timer jitter is WARN under QEMU TCG (p99 2001 us, max 563671.4 us). Live Gemini during recording: 15/15 successful requests, zero fallbacks, zero failures.

## Why QNX
Bounded latency under load, fault containment by address space, and recovery you can verify - as kernel primitives instead of conventions.

## Challenges / what's next
Honest limitations: QEMU TCG jitter is WARN, VirtualBox is blocked, Raspberry Pi 5 was not tested, the Python engine is not hard real-time, exact replay is guaranteed only for the deterministic extractor, the journal is RAM-only, and the final film/narration/edit are owner-handled. See `docs/LIMITATIONS.md`.

## Built with
QNX 8.0, C, Python (stdlib), JavaScript, Gemini API (optional extractor), QEMU.

