# QNX 8.0 setup and verification

Verified target: **QNX 8.0 x86_64** on **QEMU TCG multiboot**.  
Toolchain: **QNX SDP 8.0 `qcc`**, GCC 12.2.0, `gcc_ntox86_64`.

This document distinguishes host-mock verification from genuine QNX verification. Host-mock results never satisfy the QNX gate.

## 1. Requirements

- QNX SDP 8.0 (QNX Everywhere, free non-commercial edition) and a QNX 8.0 target.
- `qcc`, `make`, `ssh`, `scp`, and a POSIX shell.
- Root on the target for real-time priorities.
- QEMU TCG for the recorded x86_64 target; Raspberry Pi 5 is an intended target but was not tested here.

Do not commit license keys, account credentials, SDK files, or target images.

## 2. Build

From a shell where the QNX SDP environment is active:

```sh
source <QNX_SDP>/qnxsdp-env.sh
cd qnx
make qnx
```

This builds seven artifacts under `qnx/build/qnx-gcc_ntox86_64`:

`libllclient.so`, `ll_supervisor`, `ll_governor`, `ll_bus`, `ll_ctl`, `ll_selftest`, `ll_rm`.

For a Raspberry Pi 5 target, use `make qnx ARCH=gcc_ntoaarch64le`; that target was not validated in this session.

If `make qnx` is unavailable on the host, the direct `qcc` commands in `qnx/Makefile` are the authoritative build lines. `scripts/build_qnx.sh` was unreliable under MSYS2/make on the recorded host.

Host-only logic build:

```sh
cd qnx
make host
make syntax
```

This uses the original minimal host test double in `qnx/host/`; it is **not** QNX and cannot produce QNX evidence.

## 3. Boot QNX under QEMU

VirtualBox stalled at the QNX boot loader on the recorded host. QEMU WHPX failed the LAPIC timer. QEMU TCG is the working runtime.

Example (paths are local placeholders):

```text
<QEMU>/qemu-system-x86_64.exe -accel tcg,thread=multi -smp 2 -m 384 \
  -cpu max -kernel <QNX_VM>/output/ifs.bin \
  -drive file=<QNX_VM>/output/disk-qemu.vmdk,format=vmdk,if=ide \
  -netdev user,id=n0,hostfwd=tcp:127.0.0.1:2224-:22,hostfwd=tcp:127.0.0.1:8015-:8015 \
  -device virtio-net-pci,netdev=n0 -display none -serial file:<QNX_VM>/output/serial.log
```

Wait for `Startup complete` in the serial log.

On the recorded target, guest port `8000` had a ghost listener. The live stack therefore used guest port **8015**, with host `8000` forwarded to guest `8015` when a browser tunnel was needed.

```sh
ssh -N -L 127.0.0.1:8000:127.0.0.1:8015 -p 2224 root@127.0.0.1
```

## 4. SSH

```powershell
ssh -i $HOME/.ssh/id_ed25519 -p 2224 `
  -o StrictHostKeyChecking=accept-new `
  -o MACs=hmac-sha2-256 -o ConnectTimeout=15 root@127.0.0.1
```

Without `MACs=hmac-sha2-256`, the recorded QNX SSH server reported `Corrupted MAC on input`.

QNX root may lack the `schedule` ability by default. Use:

```sh
on -A root,allow,schedule -T console_t -p 50 <command>
```

The comma-separated ability list is required.

## 5. Deploy

```sh
export TARGET_HOST=127.0.0.1
export TARGET_PORT=2224
export TARGET_USER=root
export TARGET_DIR=/data/lifeline
./scripts/deploy_qnx.sh
```

The script copies binaries, the app, tests, and scripts. The supervisor uses `posix_spawnp("python3", ...)` with `PATH=/proc/boot:/system/bin`. The Python bridge normally receives `LD_LIBRARY_PATH=/data/lifeline/bin` from the supervisor.

## 6. Verify on genuine QNX

```sh
cd /data/lifeline
sh scripts/verify_qnx.sh
/system/bin/python3 scripts/check_evidence.py evidence/qnx
```

Expected: `VERDICT: QNX VERIFIED`. Current detailed output is `evidence/qnx/VERDICT.txt`. It contains one disclosed WARN: timer jitter under QEMU TCG (`ticks=438` vs `>=900`, p99 2001 us, max 563671.4 us). Do not present that WARN as a PASS.

The verification covers:

- QNX identity and non-mock build.
- SCHED_FIFO priorities.
- Priority inheritance.
- Bounded `MsgSend`.
- Killed-bus and killed-governor recovery.
- Engine crash, journal replay, and identical ledger head.
- Watchdog hang detection and replacement.
- `/dev/lifeline` resource manager and ingest.

## 7. Demo

On the target:

```sh
cd /data/lifeline
sh scripts/start_stack.sh
```

The script defaults to `LL_HOST=0.0.0.0` and `LL_PORT=8015`. It prints a session fault token; enter that token in the Resilience Center.

```sh
bin/ll_ctl status
bin/ll_ctl events
cat /dev/lifeline/status
echo "field_team: Road R3 impassable" > /dev/lifeline/ingest
```

The Resilience Center is the eighth nav view. Fault injection requires `-F` **and** `LIFELINE_FAULT_TOKEN`; controls are limited to engine, bus, governor, and resource manager with a cooldown. `hang` uses SIGSTOP and relies on heartbeat/watchdog recovery.

## 8. Host verification

```sh
make host
make syntax
cd ../app && python -m unittest discover -s tests
cd .. && python qnx/tests/e2e_recovery.py evidence/host/e2e_host_mock.json
```

`evidence/host/e2e_host_mock.json` is labelled `platform: HOST-MOCK`, `genuine_qnx: false`.

## 9. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `Corrupted MAC on input` | add `-o MACs=hmac-sha2-256` |
| `name_attach: Operation not permitted` | run as root; kill the old stack first |
| `rt_priorities_granted=false` | run through `on -A root,allow,schedule` |
| Engine does not start | `app/run.py` missing, or `python3` not on `PATH` |
| `/dev/lifeline` missing | `ll_rm` failed to attach; inspect the supervisor log |
| `/dev/lifeline/status ... no children` | checker must read `sup.children` |
| Timer tests hang | keep relative timeouts in the Codelab; do not reintroduce the absolute-timeout bug |
| Optional fixed-priority case hangs | leave `LL_TEST_FIXED` unset |
| QEMU hangs at LAPIC | use `-accel tcg`; WHPX is unsupported here |
| QNX stalls at IPL in VirtualBox | use QEMU multiboot |
| Guest port 8000 ghost listener | use guest 8015 and tunnel host 8000 -> guest 8015 |
