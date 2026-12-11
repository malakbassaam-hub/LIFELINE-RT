#!/usr/bin/env bash
# Cross-compiles the real-time layer with qcc. Retries with documented fallbacks if the SDK on your
# machine lacks an optional library/symbol; every attempt is logged to evidence/qnx/build.log.
set -u
. "$(dirname "$0")/env.sh"
command -v qcc >/dev/null || { echo "qcc not found: source qnxsdp-env.sh first (scripts/setup_qnx.sh)"; exit 1; }
mkdir -p "$ROOT/evidence/qnx"; LOG="$ROOT/evidence/qnx/build.log"
{ echo "# build $(date -u +%FT%TZ) ARCH=$ARCH"; qcc -V 2>&1 | head -3; } > "$LOG"
cd "$ROOT/qnx" || exit 1
try() { echo "## make qnx $*" | tee -a "$LOG"; make clean >/dev/null 2>&1; make qnx ARCH="$ARCH" "$@" >>"$LOG" 2>&1; }
if try; then V="full"
elif try QNX_SOCK=""; then V="without -lsocket (sockets are in libc on this SDK)"
elif try QNX_ABIL=""; then V="without LL_USE_ABILITIES (procmgr_ability symbols unavailable)"
elif try QNX_SOCK="" QNX_ABIL=""; then V="without -lsocket and without abilities"
else echo "BUILD FAILED. See $LOG"; tail -30 "$LOG"; exit 1; fi
echo "BUILD OK ($V)" | tee -a "$LOG"
ls -l "build/qnx-$ARCH" | tee -a "$LOG"
