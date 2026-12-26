#!/bin/sh
set -eu
cd "$(dirname "$0")"
export GOTOOLCHAIN=local
if [ "$(go env GOVERSION)" != go1.27.5 ]; then
 echo 'Use Go 1.27.5. This lab depends on that compiler source layout.' >&2
 exit 1
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
logs="$PWD/replay"
mkdir -p "$logs"
ulimit -c 0
python3 overlay.py "$work"
gofmt -w "$work/ssa.go"
go build -overlay "$work/overlay.json" -o "$work/directcompile" cmd/compile
CGO_ENABLED=0 go build -tags=wasmstatic -o "$work/stock" ./guest
if "$work/stock" >"$work/stock.log" 2>&1; then echo 'Expected the unmodified stub to panic' >&2; exit 1; fi
grep -m1 'panic: Probe stub ran' "$work/stock.log" >"$logs/stock.log"
sh buildguest.sh "$work" static
"$work/static.bin" >"$logs/static.log"
grep 'answer=42 hash=1588070907' "$logs/static.log"
python3 vary.py "$work/variant.wasm"
sh buildguest.sh "$work" changed "$work/variant.wasm"
"$work/changed.bin" >"$logs/variant.log"
grep 'answer=43 hash=1588070907' "$logs/variant.log"
if [ "${1:-}" = static ]; then exit 0; fi
sh buildguest.sh "$work" plugin
CGO_ENABLED=1 go build -o "$work/host" ./host
python3 extract.py "$work/plugin" "$logs"
GODEBUG=asyncpreemptoff=0 "$work/host" "$work/nodes.so" > "$logs/default.log"
GODEBUG=asyncpreemptoff=1 "$work/host" "$work/nodes.so" > "$logs/asyncpreemptoff.log"
python3 report.py "$logs"
