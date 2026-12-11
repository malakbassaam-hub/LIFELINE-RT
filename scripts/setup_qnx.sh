#!/usr/bin/env bash
# Checks the host for everything needed to build LIFELINE-QNX. Installs nothing by itself:
# the QNX SDP 8.0 licence is accepted by you, in your own QNX account.
. "$(dirname "$0")/env.sh"
ok=1
say() { printf '%-34s %s\n' "$1" "$2"; }
if command -v qcc >/dev/null 2>&1; then say "qcc (QNX compiler)" "OK: $(command -v qcc)"; else
  say "qcc (QNX compiler)" "MISSING"; ok=0
  cat <<MSG

  1. Get the free QNX SDP 8.0:  https://qnx.software/en/developers/get-started/qnx-everywhere
  2. Install it with QNX Software Center, then in THIS shell run:
         source ~/qnx800/qnxsdp-env.sh        (path depends on where you installed it)
  3. Re-run this script.

MSG
fi
[ -n "${QNX_TARGET:-}" ] && say "QNX_TARGET" "OK: $QNX_TARGET" || { say "QNX_TARGET" "not set (source qnxsdp-env.sh)"; ok=0; }
command -v make >/dev/null && say "make" OK || { say "make" MISSING; ok=0; }
command -v ssh  >/dev/null && say "ssh/scp (deploy)" OK || say "ssh/scp (deploy)" "missing: needed by deploy_qnx.sh"
command -v python3 >/dev/null && say "python3 (host tests)" "OK $(python3 --version 2>&1)" || say "python3 (host tests)" "missing (optional)"
cat <<MSG

Target: QNX 8.0 in QEMU or on a Raspberry Pi 5 (any supported target works).
After the QNX image boots, set TARGET_HOST / TARGET_PORT / TARGET_USER (see scripts/env.sh) and run:
    scripts/build_qnx.sh && scripts/deploy_qnx.sh && scripts/run_on_target.sh
The target needs a Python 3 interpreter for the web engine. Check:  ssh \$TARGET_USER@\$TARGET_HOST 'python3 --version'
If it is missing, see docs/QNX_SETUP.md ("Python on the target"); the C real-time layer and
scripts/verify_qnx.sh evidence checks (selftest, supervisor, bus, governor, /dev/lifeline) work without it.
MSG
[ $ok = 1 ] && echo "READY" || { echo "NOT READY"; exit 1; }
