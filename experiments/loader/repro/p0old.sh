#!/bin/bash
set -eu
cd "$(dirname "$0")"
(
    set -x
    if [ ! -d tools/go121/go ]; then
        mkdir -p tools/go121
        curl -fsSL --retry 2 -o tools/go1.21.13.linux-amd64.tar.gz https://go.dev/dl/go1.21.13.linux-amd64.tar.gz
        echo '502fc16d5910562461e6a6631fb6377de2322aad7304bf2bcd23500ba9dab4a7  tools/go1.21.13.linux-amd64.tar.gz' | sha256sum -c -
        tar -xzf tools/go1.21.13.linux-amd64.tar.gz -C tools/go121
        cp -r tools/go121/go/src/cmd/internal tools/go121/go/src/cmd/objfile
    fi
    SDK=go121/go source ./env.sh
    go version
    go env GOROOT CGO_ENABLED
    cd src/eh/jit
    go build -o "$BASE/work/eh/patch121" ./patchgc
    timeout 220s "$BASE/work/eh/patch121"
    go test -c -o "$BASE/work/eh/jit121.test" .
    timeout 90s "$BASE/work/eh/jit121.test" -test.v -test.run '^TestJitSimpleFunctions$'
) >logs/p0-eh121.log 2>&1
