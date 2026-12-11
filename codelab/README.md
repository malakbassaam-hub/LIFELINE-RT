# Codelab: deadline-aware, fault-tolerant services on QNX 8.0

**You will learn** (about 60-90 minutes): native message passing, pulses and timers, priority inheritance vs priority inversion, bounded IPC with kernel timeouts, a resource manager, and what a supervisor adds. Each step is a small C file you build with `qcc` and *measure*.
**Requires:** QNX SDP 8.0 (free via QNX Everywhere), a QNX 8.0 target (QEMU or Raspberry Pi 5) you can `ssh`/`scp` to, and root on it (real-time priorities). Basic C.
**Verified:** all five steps were built with QNX SDP 8.0 `qcc` and run on a QNX 8.0 x86_64 target. Transcript: `../evidence/qnx/codelab.txt`. The target is QEMU TCG, so timer jitter is much larger than on hardware; the mechanisms, replies, timeout, and resource manager results are real.

## 0. Build
```bash
source ~/qnx800/qnxsdp-env.sh
cd codelab && make              # ARCH=gcc_ntoaarch64le for aarch64
scp -r build root@<target>:/data/codelab
```

## Step 1 - Message passing: `step1_server.c`, `step1_client.c`
Concept: a server owns a *channel*; `name_attach` publishes it as `/dev/name/local/codelab_echo`; a client `name_open`s it and `MsgSend` **blocks until the server calls `MsgReply`**. Pulses arrive on the same channel with `rcvid == 0`, so one `MsgReceive` loop handles both.
Run: `./step1_server &` then `./step1_client`.
Check: `reply #1: echo: hello QNX`; `ls /dev/name/local/` lists `codelab_echo`.
Try: run the client ten times; `count` increments. Kill the server and run the client: `name_open` fails with `ENOENT`.

## Step 2 - Timers deliver pulses: `step2_timer.c`
Concept: `SIGEV_PULSE_INIT` makes a POSIX timer send a pulse to your channel instead of a signal. Your thread wakes in `MsgReceive` at the next period.
Run as root: `./step2_timer`. Check: prints mean and worst jitter over 2000 ticks at 1 kHz. Record both.
Try: run `while :; do :; done &` three times (more than your CPU count), rerun, and compare. Then lower the thread priority in the source (`sched_priority = 5`) and compare again. Higher priority should keep jitter bounded under load.

## Step 3 - Priority inheritance: `step3_inversion.c`
Concept: when a client sends to a server, the server thread works at the *client's* priority for that message (unless the channel is `_NTO_CHF_FIXED_PRIORITY`). The program runs a priority-45 client, a priority-10 server, and priority-20 CPU hogs on every CPU.
**Warning:** it saturates all CPUs for ~3 seconds. Run as root on the target.
Expected: `default (inherits)` completes 10/10 replies in microseconds. Record your numbers.
Optional: `./step3 any-argument` also runs the fixed-priority case. On this QNX 8.0 target that case can block in `MsgSend` even with a timer, so it is off by default; run it only with an external timeout.
Try: raise the hogs to priority 50; what changes and why?

## Step 4 - Bounded blocking: `step4_timeout.c`
Concept: `TimerTimeout(..., _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, ...)` arms a kernel timeout for the **next** blocking call. By default `ntime` is a **relative** interval; add `TIMER_ABSTIME` only for an absolute deadline. A wedged server can no longer hang its caller.
Expected: `MsgSend gave up after ~100 ms (asked for 100)`.
Try: change the timeout to 20 ms and 500 ms and plot measured vs requested.

## Step 5 - Everything is a file: `step5_resmgr.c`
Concept: `resmgr_attach` creates `/dev/hello/counter`; open/read/write become messages to your handlers.
Run: `./step5 &` then `cat /dev/hello/counter` (several times) and `echo 100 > /dev/hello/counter; cat /dev/hello/counter`.
Expected: 1, 2, 3 ... then 101. Try: add a second resource `/dev/hello/reset`.

## Verified target transcript (QNX 8.0 x86_64, QEMU TCG)

```text
step1: reply #1: echo: hello QNX; reply #2: echo: hello QNX
step2: 2000 ticks at 1 kHz: mean jitter 13494212.4 us, worst 26923102.5 us
step3: default (inherits) 10/10 replies, worst 1168 us
step4: MsgSend gave up after 102.4 ms (asked for 100)
step5: read1=1, read2=2, after_write=101
```

Step 2's jitter is dominated by QEMU TCG, not by the timer mechanism. On hardware
record the same command; do not present the emulator number as hardware timing.

## Step 6 - Put it together (reading, not typing)
Open `../qnx/src/ll_supervisor.c` (restart + recovery timing), `ll_governor.c` (periodic pulse + deadline accounting), `ll_bus.c` (thread pool + inheritance) and run `../scripts/verify_qnx.sh` to see all of it measured on your target.

## Wrap-up questions
1. Why does the kernel timeout apply to the *next* call only?
2. Which of the five steps would still work on Linux, and which would not? Why?
3. What breaks if a server replies to a client that already timed out?
