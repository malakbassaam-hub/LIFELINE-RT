#!/usr/bin/env bash
# Copies binaries + the web engine to the QNX target over scp/ssh.
set -e
. "$(dirname "$0")/env.sh"
SSH="ssh -p $TARGET_PORT -o StrictHostKeyChecking=accept-new $TARGET_USER@$TARGET_HOST"
SCP="scp -P $TARGET_PORT -o StrictHostKeyChecking=accept-new -r"
B="$ROOT/qnx/build/qnx-$ARCH"
[ -x "$B/ll_supervisor" ] || { echo "build first: scripts/build_qnx.sh"; exit 1; }
$SSH "mkdir -p $TARGET_DIR/bin $TARGET_DIR/evidence"
$SCP "$B"/* "$TARGET_USER@$TARGET_HOST:$TARGET_DIR/bin/"
$SCP "$ROOT/app" "$TARGET_USER@$TARGET_HOST:$TARGET_DIR/"
$SCP "$ROOT/qnx/tests" "$ROOT/scripts" "$TARGET_USER@$TARGET_HOST:$TARGET_DIR/"
$SSH "chmod +x $TARGET_DIR/bin/* $TARGET_DIR/scripts/*.sh"
echo "deployed to $TARGET_USER@$TARGET_HOST:$TARGET_DIR"
