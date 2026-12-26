#!/bin/bash
set -eu
cd "$(dirname "$0")"
source env.sh
cd work/lab
go tool compile -p dyn/spin -o p4/loop.a -S spin/spin.go >../../logs/p4-loop.asm 2>&1
go build -o ../testp4 ./p4
go version -m ../testp4 >../../logs/p4-host.txt
go tool objdump -s '^probe.local/lab/spin.Loop$' ../testp4 >../../logs/p4-static.asm
for procs in 1 4; do
    for mode in default off; do
        export GOMAXPROCS=$procs
        unset GODEBUG
        if [ "$mode" = off ]; then export GODEBUG=asyncpreemptoff=1; fi
        prefix="../../logs/p4-$procs-$mode"
        timeout -k 2s 25s ../testp4 7 >"$prefix.log" 2>&1
        timeout -k 2s 12s ../testp4 1 "$prefix.trace" >"$prefix-trace.log" 2>&1
        go tool trace -d=parsed "$prefix.trace" >"$prefix.events"
    done
done
