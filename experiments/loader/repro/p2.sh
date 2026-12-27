#!/bin/bash
set -eu
cd "$(dirname "$0")"
source env.sh
cd work/lab
go tool compile -p dyn/frames -S -m=2 -o p2/frames.a frames/stack.go >../../logs/p2-frames.asm 2>&1
go build -gcflags='probe.local/lab/p2=-m=2' -o ../testp2 ./p2 2>../../logs/p2-build.log
go version -m ../testp2 >../../logs/p2-host.txt
timeout -k 2s 12s ../testp2 >../../logs/p2.log 2>&1
timeout -k 2s 12s ../testp2 edge >../../logs/p2-edge.log 2>&1
