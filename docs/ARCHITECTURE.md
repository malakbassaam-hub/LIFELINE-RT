# LIFELINE RT architecture

## System layers

```mermaid
flowchart TB
  subgraph UI[Browser UI]
    V8[Eight views<br/>city, map, intelligence, network,<br/>plans, agents, audit, resilience]
  end

  subgraph APP[Decision engine - Python]
    PIPE[Pipeline and deterministic fallback]
    GEM[Optional Gemini extractor]
    LEDGER[SHA-256 ledger]
    REPLAY[Journal replay and head check]
  end

  subgraph QNX[QNX 8.0 native layer]
    SUP[Supervisor]
    BUS[Journal bus]
    GOV[Deadline governor]
    RM[Resource manager]
  end

  V8 -->|HTTP JSON| PIPE
  PIPE --> GEM
  PIPE --> LEDGER
  PIPE <-->|bounded IPC| BUS
  PIPE -->|stage begin/end| GOV
  SUP -->|spawn / reap / restart| PIPE
  SUP <-->|health and pulses| BUS
  SUP <-->|health and pulses| GOV
  RM -->|/dev/lifeline| PIPE
  BUS -->|replay on restart| REPLAY
```

## QNX process model

```mermaid
flowchart LR
  BROWSER[Browser] -->|HTTP| ENGINE[Decision engine<br/>Python]
  ENGINE -->|journal append| BUS[ll_bus<br/>priority 40]
  ENGINE -->|stage messages| GOV[ll_governor<br/>priority 50]
  SUP[ll_supervisor<br/>priority 55] -->|spawn / SIGKILL / restart| ENGINE
  SUP -->|health pulses| BUS
  SUP -->|health pulses| GOV
  GOV -->|stall pulse| SUP
  RM[ll_rm<br/>priority 20] -->|status / journal / ingest| ENGINE
```

Each box is a separate QNX process and address space. The supervisor owns process lifecycle. The bus owns the journal. The governor owns timer and deadline observation. The resource manager exposes a file interface. The engine remains a Python application; the real-time boundary and recovery proof are native QNX C.

## Verified recovery sequence

```mermaid
sequenceDiagram
  participant U as Operator
  participant E as Engine
  participant G as Governor
  participant S as Supervisor
  participant B as Journal bus
  U->>E: Trigger authorized engine_hang
  G-->>S: Stall pulse after heartbeat loss
  S->>E: SIGKILL
  S->>E: Spawn replacement
  E->>B: Replay journal
  B-->>E: Ordered actions and stored ledger head
  E->>E: Recompute SHA-256 ledger head
  E-->>S: Ready only if head matches
  S-->>U: Recovery proof and timeline
```

A restart alone is not called recovery. The UI marks recovery verified only after the supervisor observes readiness and the replayed ledger head matches the pre-crash head.

## Data and trust boundaries

- Report text is untrusted data.
- Gemini may propose claims only; claims are validated against grounded quotes and allowed subjects/attributes.
- The independent critic and human approval remain mandatory.
- The default extractor is deterministic rules, which makes exact replay possible.
- QNX evidence and host-mock evidence are stored separately and labelled.
- The synthetic city and scenario are illustrative, not a live emergency system.

## Security model

- Fault injection is disabled unless the supervisor is started with `-F` and a non-empty `LIFELINE_FAULT_TOKEN`.
- The server compares the fault token in constant time, admits only predefined services, and applies a cooldown.
- Each native service drops physical-memory access with `procmgr_ability`; only the supervisor retains spawn.
- The resource manager validates host, session, and port before building HTTP requests and uses a bounded connect.
- The public repository contains no API keys, fault tokens, QNX SDK files, system images, or private deployment files.

## Related documents

- [QNX_ARCHITECTURE.md](QNX_ARCHITECTURE.md) - mechanism-by-mechanism detail.
- [QNX_SETUP.md](QNX_SETUP.md) - build, deploy, boot, and verify.
- [LIMITATIONS.md](LIMITATIONS.md) - verified boundaries and WARN/NOT TESTED items.
- [reports/LIFELINE_RT_TECHNICAL_REPORT.pdf](reports/LIFELINE_RT_TECHNICAL_REPORT.pdf) - final technical report.
