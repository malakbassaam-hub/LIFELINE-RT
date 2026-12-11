#!/usr/bin/env bash
# Pull evidence from the target to the host and evaluate it there (use when the target has no Python).
. "$(dirname "$0")/env.sh"
mkdir -p "$ROOT/evidence/qnx"
scp -P "$TARGET_PORT" -r "$TARGET_USER@$TARGET_HOST:$TARGET_DIR/evidence/qnx/*" "$ROOT/evidence/qnx/"
python3 "$ROOT/scripts/check_evidence.py" "$ROOT/evidence/qnx" | tee "$ROOT/evidence/qnx/VERDICT.txt"
