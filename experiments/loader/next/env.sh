#!/usr/bin/env bash
set -euo pipefail
: "${LAB:?Set LAB to a completed P0-P7 replay directory}"
: "${NEXT:?Set NEXT to an empty scratch workspace for these follow-ups}"
ROOT=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
export ROOT LAB NEXT
test -e "$LAB/work/test7"
test -d "$LAB/tools/go-lab"
mkdir -p "$NEXT"/{logs,work}
unset GODEBUG GOEXPERIMENT GOFLAGS GOARCH GOOS SDK WASM_IR_PATH PYTHONOPTIMIZE
export GOWORK=off GOGC=100
SDK=go-pk source "$LAB/env.sh"
test "$(go env GOVERSION)" = go1.27.5
