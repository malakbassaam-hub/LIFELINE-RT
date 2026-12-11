# Architecture: why LIFELINE needs a real-time microkernel OS

## The problem
A crisis decision tool is used when infrastructure is failing. Three properties matter more than features:
1. **Bounded latency** - an approval or a road-closure update must not wait behind bulk work.
2. **Fault containment** - a crash in the language-model client, parser or planner must not lose the decision record.
3. **Evidence of recovery** - after a crash the operator must be able to *prove* the state is what it was.

A general-purpose OS can approximate these; QNX provides them as kernel-level primitives.

## Process model (each box is a separate QNX process / address space)
```
                 +-------------------+  heartbeat msg / stage begin-end msgs   +------------------+
 browser <-HTTP->|  engine (Python)  |---------------------------------------->|  ll_governor     |
                 |  LIFELINE app     |  journal append msgs                    |  prio 50, 100 Hz |
                 +---------+---------+----+                                    |  timer pulses    |
   /dev/lifeline/*         |              |                                    +--------+---------+
   (ll_rm, prio 20) -HTTP->+              v                                             | stall pulse
                                  +---------------+      spawn / reap / restart  +------v---------+
                                  |   ll_bus      |<-----------------------------|  ll_supervisor |
                                  | journal, prio40|     (pulses, name_open       |  prio 55       |
                                  +---------------+      readiness polling)       +----------------+
```
Names: `lifeline_gov`, `lifeline_bus`, `lifeline_sup` (visible under `/dev/name/local/`); resource manager `/dev/lifeline/{status,journal,ingest}`.

## Mechanism by mechanism
**Native message passing.** One fixed-size request/reply struct (`llrt.h`, 4 KB payload). Clients are synchronous (`MsgSend` blocks until `MsgReply`), so there is no queue to overflow and no unbounded buffering.

**Priority inheritance.** Server threads in `ll_bus` run at base priority 40 but inherit the sender's priority while serving a message. The self-test isolates the effect: a priority-45 client, a priority-10 server and priority-20 CPU hogs on every CPU. With a default channel the server is boosted past the hogs; with `_NTO_CHF_FIXED_PRIORITY` it is not, and the client times out (classic inversion). The journal lock is a `PTHREAD_PRIO_INHERIT` mutex for the same reason.

**Timers and pulses.** The governor's 100 Hz tick is a `CLOCK_MONOTONIC` timer with `SIGEV_PULSE`; each tick measures its own jitter against the ideal release time, checks in-flight stage budgets and the engine heartbeat. Child-death and engine-stall notifications are pulses (`MsgSendPulse`), which cannot block the sender, so a sick component cannot stall the thing that is trying to report it.

**Bounded blocking.** `ll_client.c` arms `TimerTimeout(_NTO_TIMEOUT_SEND|_NTO_TIMEOUT_REPLY)` before every `MsgSend`: 250 ms maximum, expressed as an **absolute** monotonic deadline so partial waits cannot extend it.

**Deadline-aware execution.** The engine brackets each mutating request with `STAGE_BEGIN(name, budget_us)` / `STAGE_END(token)`. The governor reports elapsed time, flags a miss, and on a tick counts an *in-flight overrun* before the stage finishes. Budgets are constants in `qnxrt.py` (step 400 ms, plan/replan 250 ms, decide 100 ms, ...). They observe; they do not alter engine results (the engine must stay deterministic).

**Process isolation and recovery.** The decision engine's state is a deterministic function of its ordered action list, and its ledger is a SHA-256 hash chain (`ledger.py`). The bus stores that action list and the ledger head after each action in its own address space. On restart the engine replays the journal and compares its head with the stored one: `replay_journal()` in `server.py`. A mismatch is reported in the UI and in `/api/qnx`, never hidden. If the **bus** dies, the engine keeps serving and keeps a mirror; after the supervisor restarts the bus the engine clears and resends (`_resync_locked`). If the engine **hangs**, heartbeats stop, the governor pulses the supervisor, and the supervisor kills and restarts it (SIGKILL), recording recovery time per process.

**Resource manager.** `ll_rm.c` is a thin `resmgr/iofunc` shell over portable logic (`ll_rm_core.c`). Any QNX process or shell script can read telemetry or inject a report without HTTP or a library.

**Health monitoring and controlled faults.** A supervisor health thread pings the bus and governor every second. Three consecutive IPC timeouts while a process is marked up emit `LL_PULSE_UNRESPONSIVE`, which the main loop turns into SIGKILL/restart. Demo fault injection is disabled unless the supervisor is started with `-F` and the environment holds `LIFELINE_FAULT_TOKEN`; the Python server compares `X-Fault-Token` in constant time, admits only predefined services, and enforces a 2 s per-service cooldown. A supervisor-side 24-entry ring (`seq`, age, kind, service, detail, ms) feeds the Resilience Center timeline.

**Security policy.** After setup each service calls `procmgr_ability()` to deny and *lock* physical-memory access; all but the supervisor also deny `spawn`. The resource manager validates `-H`/`-s`/`-p` before building an HTTP request and uses a 3 s nonblocking-connect deadline, so a bad session cannot inject headers.

## What is deliberately not claimed
- The Python engine itself is not hard real-time. QNX bounds *the layer around it*; the budgets are measured and enforced as detection, not as pre-emption of the engine.
- Replay is exact in the default deterministic (rules) extractor mode. With the optional Gemini extractor, replay re-queries a non-deterministic model and the head check may legitimately report a mismatch.
