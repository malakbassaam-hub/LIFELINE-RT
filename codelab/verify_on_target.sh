#!/bin/sh
# Runs the five codelab steps on a QNX 8.0 target and leaves a transcript.
set -u
B="/data/codelab/build/qnx-gcc_ntox86_64"
OUT="${1:-/data/lifeline/evidence/qnx/codelab.txt}"
: > "$OUT"

say() { echo "$*" | tee -a "$OUT"; }
run_on() { on -A root,allow,schedule -T console_t -p 50 "$@" 2>&1 | tee -a "$OUT"; }

say "== uname =="
uname -a | tee -a "$OUT"

say "== step1: message passing =="
pkill step1_server 2>/dev/null || slay step1_server 2>/dev/null
"$B/step1_server.exe" >/tmp/codelab_step1_server.log 2>&1 &
sleep 1
"$B/step1_client.exe" 2>&1 | tee -a "$OUT"
"$B/step1_client.exe" 2>&1 | tee -a "$OUT"
pkill step1_server 2>/dev/null || slay step1_server 2>/dev/null

say "== step2: pulse timer =="
run_on "$B/step2_timer.exe"

say "== step3: priority inheritance =="
run_on "$B/step3_inversion.exe"

say "== step4: bounded IPC =="
run_on "$B/step4_timeout.exe"

say "== step5: resource manager =="
pkill step5_resmgr 2>/dev/null || slay step5_resmgr 2>/dev/null
"$B/step5_resmgr.exe" >/tmp/codelab_step5.log 2>&1 &
sleep 1
say "read1=$(cat /dev/hello/counter 2>&1)"
say "read2=$(cat /dev/hello/counter 2>&1)"
echo 100 > /dev/hello/counter 2>&1
say "after_write=$(cat /dev/hello/counter 2>&1)"
pkill step5_resmgr 2>/dev/null || slay step5_resmgr 2>/dev/null

say "== codelab complete =="
