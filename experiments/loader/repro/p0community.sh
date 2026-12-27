#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go source ./env.sh
(
    set -x
    cd src/hotgraft
    git rev-parse HEAD
    go version
    go env GOROOT CGO_ENABLED
    timeout -k 5s 200s go test -count=1 -timeout 90s -gcflags=all=-l '-ldflags=-checklinkname=0 -s=false' -run '^(TestApply|TestDeferReturn)$' -v ./agent
) >logs/p0-hg.log 2>&1
(
    set -x
    cd src/sonic/loader
    git rev-parse HEAD
    go version
    go env CGO_ENABLED
    timeout -k 5s 180s go test -count=1 -timeout 90s -run '^TestLoad$' -v .
) >logs/p0-sonic.log 2>&1
grep -q -- '--- PASS: TestLoad ' logs/p0-sonic.log
