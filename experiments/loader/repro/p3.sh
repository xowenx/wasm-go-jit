#!/bin/bash
set -eu
cd "$(dirname "$0")"
source env.sh
cd work/lab
go tool compile -p dyn/roots -o p3/roots.a -S -m=2 -live roots/refs.go >../../logs/p3-roots.asm 2>&1
go build -gcflags='probe.local/lab/p3=-m=2 -live' -o ../testp3 ./p3 2>../../logs/p3-build.log
go tool objdump -s '^main.factory$' ../testp3 >../../logs/p3-factory.asm
go version -m ../testp3 >../../logs/p3-host.txt
timeout -k 2s 40s ../testp3 >../../logs/p3.log 2>&1
GODEBUG=gccheckmark=1,clobberfree=1 timeout -k 2s 60s ../testp3 >../../logs/p3-checkmark.log 2>&1
GODEBUG=gcshrinkstackoff=1,asyncpreemptoff=1 timeout -k 2s 45s ../testp3 >../../logs/p3-noshrink-noasync.log 2>&1
