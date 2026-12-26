#!/bin/bash
set -eu
cd "$(dirname "$0")"
python3 compiler/prepare.py
SDK=go-lab source env.sh
export GOGC=100
gofmt -w "$GOROOT/src/cmd/compile/main.go" "$GOROOT"/src/cmd/compile/host*.go
time go build -pgo=off -o "$BASE/work/testlab" cmd/compile
go version -m work/testlab
stat -c '%s %n' work/testlab
