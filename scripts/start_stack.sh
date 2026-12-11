#!/bin/sh
# Runs ON the QNX target. -F arms token-gated fault injection for the Resilience Center demo only.
D="${LIFELINE_DIR:-$(pwd)}"
PY="${LL_PYTHON:-python3}"
pkill ll_supervisor 2>/dev/null || slay ll_supervisor 2>/dev/null; sleep 1
cd "$D" || exit 1
if [ -z "${LIFELINE_FAULT_TOKEN:-}" ]; then
  LIFELINE_FAULT_TOKEN=$(dd if=/dev/urandom bs=24 count=1 2>/dev/null | od -An -tx1 | tr -d " \n")
  [ -n "$LIFELINE_FAULT_TOKEN" ] || LIFELINE_FAULT_TOKEN="lifeline-$(date +%s)-$$"
  export LIFELINE_FAULT_TOKEN
fi
if [ -n "${LIFELINE_FAULT_TOKEN:-}" ]; then echo "Demo fault token (enter it in the Resilience Center): $LIFELINE_FAULT_TOKEN"; fi
nohup "$D/bin/ll_supervisor" -b "$D/bin" -a "$D/app" -P "$PY" -H "${LL_HOST:-0.0.0.0}" -p "${LL_PORT:-8015}" -F > "$D/evidence/supervisor.log" 2>&1 &
echo "LIFELINE-QNX started. Open http://<target-ip>:${LL_PORT:-8015}/?session=qnx-demo  (log: $D/evidence/supervisor.log)"

