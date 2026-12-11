# Shared settings. Override by exporting before running any script.
export ARCH="${ARCH:-gcc_ntox86_64}"          # QEMU x86_64 image. Raspberry Pi 5: gcc_ntoaarch64le
export TARGET_HOST="${TARGET_HOST:-127.0.0.1}" # IP or forwarded address of the QNX target
export TARGET_PORT="${TARGET_PORT:-22}"        # ssh port (QEMU user-mode networking usually forwards one)
export TARGET_USER="${TARGET_USER:-root}"
export TARGET_DIR="${TARGET_DIR:-/data/lifeline}"   # must be writable on the target
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export ROOT
