#!/bin/sh
# Runs ON the QNX target. Produces measured evidence in $D/evidence/qnx and a PASS/FAIL verdict.
# It refuses to call anything "verified" unless uname says QNX and the binaries were built for QNX.
D="${LIFELINE_DIR:-$(pwd)}"; E="$D/evidence/qnx"; mkdir -p "$E"; cd "$D" || exit 1
PY="${LL_PYTHON:-python3}"
{ echo "uname: $(uname -a)"; echo "date: $(date)"; command -v pidin >/dev/null && pidin info; } > "$E/system.txt" 2>&1
echo "[1/4] self-test (saturates CPUs with priority-20 threads for ~10 s)"
on -A root,allow,schedule -T console_t -p 50 "$D/bin/ll_selftest" -o "$E/qnx_evidence.json" || echo "selftest failed"
for p in ll_supervisor ll_bus ll_governor ll_rm python3; do pkill "$p" 2>/dev/null || slay "$p" 2>/dev/null; done; sleep 1
LIFELINE_FAULT_TOKEN=$(dd if=/dev/urandom bs=24 count=1 2>/dev/null | od -An -tx1 | tr -d " \n"); [ -n "$LIFELINE_FAULT_TOKEN" ] || LIFELINE_FAULT_TOKEN="lifeline-$(date +%s)-$$"; export LIFELINE_FAULT_TOKEN
echo "[2/4] starting stack"
"$D/bin/ll_supervisor" -b "$D/bin" -a "$D/app" -P "$PY" -p 8000 -F > "$E/supervisor.log" 2>&1 &
sleep 20
echo "[3/4] live telemetry, resource manager, live recovery"
"$D/bin/ll_ctl" ping > "$E/ping.txt" 2>&1
"$D/bin/ll_ctl" status > "$E/status.json" 2>&1
ls -l /dev/lifeline > "$E/dev_lifeline.txt" 2>&1
cat /dev/lifeline/status > "$E/dev_lifeline_status.json" 2>&1
echo "operator: Road R3 is closed." > /dev/lifeline/ingest 2> "$E/rm_ingest_err.txt" && echo ok > "$E/rm_ingest.txt"
on -A root,allow,schedule -T console_t -p 50 "$D/bin/ll_selftest" -l -q -o "$E/qnx_recovery.json" > /dev/null 2>&1
for p in ll_supervisor ll_bus ll_governor ll_rm python3; do pkill "$p" 2>/dev/null || slay "$p" 2>/dev/null; done; sleep 1
echo "[4/4] end-to-end engine crash recovery with ledger-head verification"
if ! command -v "$PY" >/dev/null 2>&1; then echo "python3 missing on target: e2e skipped. Run scripts/collect_evidence.sh on the host."; exit 3; fi
LL_BIN="$D/bin" LL_ROOT="$D" LL_PYTHON="$PY" "$PY" "$D/tests/e2e_recovery.py" "$E/e2e_recovery.json" > "$E/e2e_recovery.txt" 2>&1
"$PY" "$D/scripts/check_evidence.py" "$E" | tee "$E/VERDICT.txt"
