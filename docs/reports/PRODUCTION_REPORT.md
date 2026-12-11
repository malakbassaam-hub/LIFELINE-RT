# LIFELINE RT Production Report

Date: 2026-12-11

## Result

`PASS` for the 28-clip raw capture set.

- Recording harness: `app/tests/final_clip_record.py`
- Recording session: `final20261211123432`
- Raw master: `clips/raw/raw_master/page@c40b164893d51b7e47e63b1133c31926.webm`
- Master duration: `412.04 s`
- Clips: `28/28 PASS`
- Total clip duration: `333.600 s`
- Format: 1920x1080, 30/1 FPS, H.264, zero audio streams
- Per-clip evidence: `clips/raw/final_clip_record.json`
- Clip index: `docs/CLIP_INDEX.md`

## Automated Recording Checks

| Check | Result | Evidence |
|---|---|---|
| All 28 clips present | PASS | `final_clip_record.json`, 28/28 |
| Clip duration >= 3.0 s | PASS | all 28 |
| 1920x1080 | PASS | all 28 |
| 30/1 FPS | PASS | all 28 |
| No audio stream | PASS | all 28 |
| Live Gemini configured | PASS | `{"mode":"gemini","live":true,"status":"Gemini live: 15 ok"}` |
| Gemini calls | PASS | `calls=15 ok=15 fallback=0 failed=0` |
| Unexpected page errors | PASS | none |
| Clip 28 included | PASS | `SCENE_15_CLIP_28_Verified_Codelab.mp4` |

## Genuine Gemini Path

- Real key: supplied through a local session credential file; not echoed, recorded, or committed.
- Host transport: `app/tools/gemini_proxy.py`, listening on `0.0.0.0:8020`.
- Guest path: `http://10.0.2.2:8020/v1beta/models/{model}:generateContent`.
- Target model: `gemini-3.5-flash-lite`.
- Target uses dummy `GEMINI_API_KEY=proxy-transport`; the real key exists only on the host.
- QNX Python cannot complete the public TLS path (`NETWORK`); the proxy exists because of that measured limitation.
- Latest live report test before recording: `status=extracted`, `extractor=gemini:gemini-3.5-flash-lite`, 3 claims, `calls=1 ok=1 fallback=0 failed=0`.
- Recording run: 15 live calls, all succeeded, zero fallback.

## Genuine QNX Evidence

Validated QNX baseline remains:

- 14/14 end-to-end checks.
- Bounded IPC: `52.2 ms`.
- Bus recovery: `3/3`, average `88.0 ms`.
- Governor recovery: `3/3`.
- Replay/ledger equality: verified.
- Verdict: `QNX VERIFIED` in `evidence/qnx/VERDICT.txt`.

Recorded live fault path:

- `engine_hang` triggered through the authorized UI token path.
- Supervisor observed the stall and killed the engine.
- Engine restarted; journal replay and ledger-head verification completed.
- UI showed verified recovery, measured timings, replay entries, and supervisor timeline events.

## Codelab

- Transcript: `evidence/qnx/codelab.txt`
- Transcript SHA256: `7E6144E2954B951C14C4313E44CB8F1133B16026C2F1EFD31D5247E01537F79C`
- Latest values: `reply #1/#2`, mean jitter `13494212.4 us`, worst `26923102.5 us`, priority inheritance worst `1168 us`, bounded IPC `102.4 ms`, `read1=1 read2=2 after_write=101`, exit `0`.
- Clip 28: `clips/raw/SCENE_15_CLIP_28_Verified_Codelab.mp4`, `21.20 s`, SHA256 `549D8C24E691830117A60761C9AF555E0649C4AC5B18909DDE2326A4EABCCE95`.
- Disclosure: clip 28 is a terminal replay rendered from the genuine transcript, not a live terminal-window screen capture. The frame labels it `transcript replay`.

## Disclosed Limitations

- QEMU TCG is the working target; VirtualBox remains blocked at the QNX boot loader.
- Strict RT jitter PASS is not claimed under TCG. The baseline jitter remains WARN (`p99 2001.0 us`, `max 563671.4 us`); the Codelab jitter is also TCG-bound.
- Guest port `8000` has a ghost listener; the live stack uses guest `8015` behind the host tunnel.
- Codelab step1/step5 processes may need manual PID cleanup because `pkill`/`slay` were unreliable.
- The 28 raw clips are silent and unedited; final music/narration/captions/transitions are not part of this set.

## Status Matrix

| Item | Status | Note |
|---|---|---|
| 28 raw clips | PASS | 28/28 verified |
| Genuine Gemini extraction in recording | PASS | 15/15 live calls, no fallback |
| QNX live fault/recovery | PASS | Recorded from live target |
| Codelab | PASS | Genuine transcript; replay clip disclosed |
| QNX strict RT jitter | BLOCKED | Cannot pass under QEMU TCG; WARN disclosed |
| VirtualBox target | BLOCKED | Boot loader failure; QEMU used |
| Final edited film | NOT TESTED | Requires edit and review |
| Public upload/submission | NOT TESTED | Requires owner account and final cut |
| Raspberry Pi 5 validation | NOT TESTED | No Pi run in this session |

## Owner Actions

- Review the owner-handled external cinematic scenes separately; do not treat clips 01-03 as external footage.
- Decide whether the final cut uses the app-side clips 01-03 or the external scenes.
- Approve the optional narration draft before recording voice-over.
- Provide the final public upload URL after the edited film is approved.
- If a Pi 5 is available, run the same Codelab and QNX verification there; do not claim Pi validation until measured.

