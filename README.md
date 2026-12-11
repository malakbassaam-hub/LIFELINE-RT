# LIFELINE RT - Real-Time Resilient Intelligence

**Crisis decision support that keeps its deadlines and survives its own crashes, built on QNX 8.0 native services.**

Author: Malak Bassam Abdulghani  
QNX Global Hackathon 2026 - suggested category: **Robotics & Medical**  
License: **MIT**

LIFELINE turns conflicting flood reports into an evidence-cited, re-plannable response plan with a human approval step. The city, roads, shelters, teams, and reports are fictional and synthetic; nothing is dispatched. The product is a complete interactive decision-support application. Under it is a genuine QNX 8.0 real-time layer with a deadline governor, isolated journal bus, process supervisor, native resource manager, verified crash recovery, and an eighth Resilience Center view.

![LIFELINE live map](docs/screenshots/ui_map.png)

## Verified status

| Item | Status | Evidence |
|---|---|---|
| Host application | PASS | 58/58 unit tests; host-mock e2e 14/14 |
| Native C/QNX implementation | PASS | QNX SDP 8.0 `qcc`, 7 artifacts, genuine QNX 8.0 x86_64 |
| Genuine QNX e2e | PASS | 14/14 checks; `evidence/qnx/VERDICT.txt` |
| Watchdog recovery | PASS | Engine hang detected, killed, restarted, recovery observed |
| Journal replay and ledger verification | PASS | Replayed ledger head equals pre-crash head |
| Priority inheritance / bounded IPC | PASS | p99 20 us inheritance; 52.2 ms bounded `MsgSend` |
| Five-stage QNX Codelab | PASS | `evidence/qnx/codelab.txt` |
| Live Gemini extraction in recording | PASS | 15/15 requests, zero fallback, zero failures |
| Raw production recordings | PASS | 28/28 clips; archive index in `docs/CLIP_INDEX.md` |
| Approved V2 visual design | PASS | `docs/screenshots/` and `media/LIFELINE_RT_QNX_recovery_preview_v2.mp4` |
| Real-time jitter under QEMU TCG | WARN | p99 2001 us, max 563671.4 us; disclosed, not a PASS |
| VirtualBox target | BLOCKED | Boot loader stall; QEMU TCG used |
| Raspberry Pi 5 target | NOT TESTED | No Pi run in this session |
| Final edited film / Devpost submission | NOT TESTED | Owner handles narration, external footage, music, edit, upload |

`scripts/check_evidence.py evidence/qnx` prints `VERDICT: QNX VERIFIED`. One disclosed WARN remains: QEMU TCG timer jitter. See `docs/LIMITATIONS.md`.

## Why this is a QNX project

| QNX capability | Implementation | Measured or observable result |
|---|---|---|
| Native message passing | `name_attach`, `MsgSend/Receive/Reply`, `qnx/src/*` | Fixed-size, bounded protocol between isolated processes |
| Priority inheritance | `ll_bus.c`, `ll_selftest.c` | Priority-45 client served promptly by priority-10 server under load; p99 20 us |
| Timers and pulses | `SIGEV_PULSE`, `ll_governor.c`, `ll_supervisor.c` | 100 Hz governor tick; watchdog and child-death events are pulses |
| Bounded blocking | `ll_client.c` `TimerTimeout` | A wedged server cannot hang the engine |
| SCHED_FIFO and memory locking | `llrt_util.c` | Governor 50 > bus 40 > resource manager 20; RT priorities granted |
| Process isolation | supervisor, bus, governor, resource manager, engine | Engine crash cannot corrupt the journal in the bus |
| Verified recovery | `ll_supervisor.c`, `qnxrt.py`, `ledger.py` | Restart is not called recovery until readiness is observed and ledger head matches |
| Resource manager | `ll_rm.c`, `ll_rm_core.c` | `/dev/lifeline/{status,journal,ingest}` works from any QNX process |
| Security policy | `procmgr_ability` | Services drop and lock physical-memory access; only supervisor can spawn |
| Controlled fault injection | `server.py`, `resilience.js` | Token-gated, rate-limited, predefined services only |

## Architecture

```mermaid
flowchart LR
  B[Browser UI] -->|HTTP| E[Decision engine<br/>Python]
  E -->|journal append| BUS[Journal bus<br/>QNX msg passing]
  E -->|STAGE_BEGIN / END| GOV[Governor<br/>100 Hz pulse]
  SUP[Supervisor] -->|spawn / restart| E
  SUP -->|health pulses| BUS
  SUP -->|health pulses| GOV
  GOV -->|stall pulse| SUP
  RM[Resource manager<br/>/dev/lifeline] -->|status / ingest| E
  BUS -->|replay on restart| E
```

Each box is a separate QNX process and address space. The engine is Python; the real-time boundary and recovery logic are native QNX C. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/QNX_ARCHITECTURE.md](docs/QNX_ARCHITECTURE.md).

## Technical report

- [LIFELINE RT Technical Report (PDF)](docs/reports/LIFELINE_RT_TECHNICAL_REPORT.pdf)
- [LIFELINE RT Technical Report (HTML source)](docs/reports/LIFELINE_RT_TECHNICAL_REPORT.html)

A top-level [MANIFEST.sha256](MANIFEST.sha256) lists SHA-256 values for every published file.

## Product capabilities

- Interactive isometric city, live maps, road and shelter state, moving response teams.
- Evidence-cited plans with invalid-decision detection and minimal re-planning.
- Decision network with dependency focus and propagation.
- Multi-agent intelligence, independent critic, mandatory human approval.
- Audit history with a hash-chained ledger.
- Resilience Center: architecture, health, fault controls, recovery proof, timeline, metrics.
- Optional Gemini extraction with deterministic rules fallback.
- Native QNX resource manager for telemetry and report ingestion.

## Screenshots

| View | Image |
|---|---|
| Live map | [ui_map.png](docs/screenshots/ui_map.png) |
| Decision network | [ui_network.png](docs/screenshots/ui_network.png) |
| Plans and approval | [ui_plans.png](docs/screenshots/ui_plans.png) |
| Resilience Center | [qnx_resilience.png](docs/screenshots/qnx_resilience.png) |
| Verified recovery | [preview_v2_verified.png](docs/screenshots/preview_v2_verified.png) |

The preview is a silent, cursor-visible recording of the approved V2 visual design: [LIFELINE_RT_QNX_recovery_preview_v2.mp4](media/LIFELINE_RT_QNX_recovery_preview_v2.mp4).

## Quick start: host application

Requires Python 3.10 or newer. Runtime dependencies are stdlib only.

```bash
git clone https://github.com/malakbassaam-hub/LIFELINE-RT.git
cd LIFELINE-RT/app
python run.py
```

Open `http://127.0.0.1:8000`. This is a host mock and is clearly not QNX evidence. Stop any QNX tunnel first or choose another port.

## Build and verify on QNX 8.0

Requires QNX SDP 8.0 (QNX Everywhere, free non-commercial edition), `qcc`, a QNX 8.0 target, root, and SSH. The verified target was QNX 8.0 x86_64 under QEMU TCG.

```sh
source /path/to/qnxsdp-env.sh
cd qnx
make qnx
```

Expected artifacts: `libllclient.so`, `ll_supervisor`, `ll_governor`, `ll_bus`, `ll_ctl`, `ll_selftest`, `ll_rm`.

Deploy to the target and verify:

```sh
export TARGET_HOST=127.0.0.1 TARGET_PORT=2224 TARGET_USER=root TARGET_DIR=/data/lifeline
./scripts/deploy_qnx.sh
ssh -p 2224 root@127.0.0.1
cd /data/lifeline
sh scripts/verify_qnx.sh
/system/bin/python3 scripts/check_evidence.py evidence/qnx
```

Expected: `VERDICT: QNX VERIFIED`, with timer jitter WARN under QEMU TCG. Full target setup, QEMU boot, SSH, port-forward, and troubleshooting instructions are in [docs/QNX_SETUP.md](docs/QNX_SETUP.md).

## Host verification

```bash
cd qnx && make host && make syntax
cd ../app && python -m unittest discover -s tests
cd .. && python qnx/tests/e2e_recovery.py evidence/host/e2e_host_mock.json
```

Host-mock evidence is labelled `platform: HOST-MOCK`, `genuine_qnx: false`. It cannot satisfy the QNX gate.

## Gemini

The optional extractor uses the official Gemini REST API. The recorded verification run used `gemini-3.5-flash-lite` and completed **15/15 live requests with zero fallbacks and zero failures** through a host-side transport, because the QNX Python runtime in the QEMU image could not complete the public TLS route. The guest never received the real key. The default extractor is deterministic rules; Gemini is opt-in.

```sh
export GEMINI_API_KEY=...        # never commit
export LIFELINE_EXTRACTOR=gemini
export GEMINI_MODEL=gemini-3.5-flash-lite
```

The repository contains no API key. See [docs/AI_DISCLOSURE.md](docs/AI_DISCLOSURE.md).

## Codelab

The five-stage QNX Codelab covers message passing, pulse timers, priority inheritance, bounded IPC, and a resource manager. It was built with SDP 8.0 and run on genuine QNX 8.0.

- [codelab/README.md](codelab/README.md)
- Transcript: [evidence/qnx/codelab.txt](evidence/qnx/codelab.txt)

## Evidence map

- `evidence/qnx/VERDICT.txt` - QNX verification result, including the disclosed WARN.
- `evidence/qnx/qnx_evidence.json` - selftest measurements.
- `evidence/qnx/live_engine_hang.json` - live authenticated engine-hang recovery.
- `evidence/qnx/e2e_recovery.json` - 14/14 end-to-end recovery run.
- `evidence/qnx/ui/` - live QNX browser acceptance, 19/19.
- `evidence/qnx/codelab.txt` - five-stage Codelab transcript.
- `evidence/host/` - host-only tests and labelled HOST-MOCK evidence.

## Production archive

The public repository is intentionally lightweight. The 28 raw silent clips and oversized master recordings are archived separately; the exact clip names, durations, and SHA-256 values are recorded in [docs/CLIP_INDEX.md](docs/CLIP_INDEX.md). The owner handles the cinematic story, narration, external footage, music, and final edit.

## Limitations

Read [docs/LIMITATIONS.md](docs/LIMITATIONS.md) before citing results.

- QEMU TCG timer jitter is WARN, not PASS.
- VirtualBox is blocked; Raspberry Pi 5 was not tested.
- The Python engine is not hard real-time; budgets detect overruns, they do not pre-empt work.
- Exact replay is guaranteed for the deterministic rules extractor, not for a non-deterministic model.
- The journal is in bus RAM and survives engine crashes, not power loss.
- Final edited film and Devpost submission are not part of this repository.

## License and attribution

MIT. See [LICENSE](LICENSE), [NOTICE.md](NOTICE.md), and [licenses/](licenses/). Font licenses are SIL OFL 1.1. No QNX source, SDK files, images, or license keys are included. QNX SDP is required separately under QNX's own license.
