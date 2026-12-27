#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go source env.sh
export CGO_ENABLED=1 GOWORK=off GOGC=100
unset WASM_IR_PATH
bench="$BASE/work/control"
mkdir -p "$bench" "$bench/noinline"
export GOCACHE="$BASE/cache/p7-control"
mkdir -p "$GOCACHE"
echo "Go cache before"
du -sh "$GOCACHE"
go version
go env GOOS GOARCH GOAMD64 CGO_ENABLED
gcc --version | head -1
cd src/target/experiments/compiler
cp guest.go.txt "$bench/guest.go"
python3 overlay.py "$bench"
gofmt -w "$bench/unified.go"
timed() { python3 "$BASE/comparison/timed.py" "$@"; }
timed host go build -pgo=off -o "$bench/host" ./host
timed compiler-plugin go build -pgo=off -buildmode=plugin -overlay "$bench/compiler-plugin.json" -o "$bench/ircompile.so" cmd/compile
time go list -deps -export -buildmode=plugin -f '{{if .Export}}packagefile {{.ImportPath}}={{.Export}}{{end}}' runtime runtime/cgo >"$bench/deps.cfg"
timed independent go build -pgo=off -overlay "$bench/overlay.json" -o "$bench/ircompile" cmd/compile
linker="$(go env GOTOOLDIR)/link"
stat -c '%s %n' "$bench"/{host,ircompile.so,ircompile,deps.cfg} "$linker"
du -sh "$GOCACHE"
go version -m "$bench/host"
go version -m "$bench/ircompile.so"
