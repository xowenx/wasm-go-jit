#!/bin/sh
set -eu
cd "$(dirname "$0")"
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
ulimit -c 0
cp lowered.wasm "$out/before.wasm"
python3 lower.py
cmp "$out/before.wasm" lowered.wasm
if command -v node >/dev/null 2>&1; then node control.mjs; fi
export CGO_ENABLED=0
go mod verify
go vet ./...
go build -o "$out/demo" .
"$out/demo"
GODEBUG=gccheckmark=1 go test -count=1 -v .
