#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go-lab source env.sh
export GOGC=100
for row in "4 main" "4 repeat" "1 single" "4 checkmark"; do
    read -r GOMAXPROCS label <<<"$row"
    export GOMAXPROCS
    unset GODEBUG
    if [ "$label" == checkmark ]; then export GODEBUG=gccheckmark=1,clobberfree=1; fi
    prefix="$BASE/logs/p6-$label"
    timeout -k 3s 100s work/testlab p6 "$prefix.pprof" >"$prefix.log" 2>&1
    tail -2 "$prefix.log"
    unset GODEBUG
    go tool pprof -top -nodecount=8 -focus='wasmjitlab/' work/testlab "$prefix.pprof" >"$prefix.top" 2>&1
done
