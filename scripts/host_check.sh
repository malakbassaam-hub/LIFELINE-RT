#!/usr/bin/env bash
# HOST-ONLY regression check (no QNX needed). Uses the test double: this is NOT QNX evidence.
set -e
. "$(dirname "$0")/env.sh"
cd "$ROOT/qnx" && make host >/dev/null && make syntax
cd "$ROOT/app" && python3 -m unittest discover -s tests
cd "$ROOT" && python3 qnx/tests/e2e_recovery.py evidence/host/e2e_host_mock.json
echo "host checks done (HOST-MOCK: logic only, not QNX)"
