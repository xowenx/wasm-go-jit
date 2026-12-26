#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go source env.sh
export GOGC=100
mkdir -p work/reference work/platform
cp src/target/experiments/compiler/guest.go.txt work/reference/guest.go
python3 src/target/experiments/compiler/overlay.py work/platform
gofmt -w work/platform/unified.go
time go build -pgo=off -overlay "$BASE/work/platform/overlay.json" -o "$BASE/work/reference/ircompile" cmd/compile
go version -m work/reference/ircompile
stat -c '%s %n' work/reference/ircompile
