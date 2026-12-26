#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go source env.sh
export GOWORK=off GOGC=100
python3 comparison/prepare.py plugin
gofmt -w work/control/perf.go
CGO_ENABLED=1 GOCACHE="$BASE/cache/p7-control" python3 comparison/timed.py instrumented-host go build -pgo=off -o "$BASE/work/control/perf" "$BASE/work/control/perf.go"
stat -c '%s %n' work/control/perf
time python3 compiler/prepare.py
time python3 comparison/prepare.py memory
SDK=go-lab source env.sh
gofmt -w "$GOROOT/src/cmd/compile/main.go" "$GOROOT"/src/cmd/compile/host*.go
export GOCACHE="$BASE/cache/p7-memory"
mkdir -p "$GOCACHE"
echo "Go cache before"
du -sh "$GOCACHE"
python3 comparison/timed.py memory go build -pgo=off -o "$BASE/work/test7" cmd/compile
go version -m work/test7
stat -c '%s %n' work/test7
go list -deps cmd/compile >logs/p7-deps.log
if grep -E '^(runtime/cgo|plugin)$' logs/p7-deps.log; then exit 1; fi
readelf -d work/test7
du -sh "$GOCACHE"
