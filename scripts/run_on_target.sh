#!/usr/bin/env bash
# Runs from the host: starts the whole stack on the QNX target (supervisor starts bus, governor, rm, engine).
. "$(dirname "$0")/env.sh"
ssh -p "$TARGET_PORT" "$TARGET_USER@$TARGET_HOST" "cd $TARGET_DIR && LL_HOST=0.0.0.0 sh scripts/start_stack.sh"
