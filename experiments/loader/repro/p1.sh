#!/bin/bash
set -eu
cd "$(dirname "$0")"
source env.sh
cd work/lab
for variant in va vb; do
    go tool compile -p "dyn/$variant" -o "p1/$variant.a" -S "$variant/code.go" >"../../logs/p1-$variant.asm"
    grep -E 't=R_CALL dyn/.+.adjust|t=R_PCREL go:string' "../../logs/p1-$variant.asm"
done
cp missing.go.txt ../missing.go
go tool compile -p dyn/missing -o p1/missing.a ../missing.go
go build -o ../testp1 ./p1
go version -m ../testp1 >../../logs/p1-host.txt
go list -deps ./p1 >../../logs/p1-deps.txt
timeout -k 2s 20s strace -f -e trace=%process,openat,mmap,mprotect,munmap -o ../../logs/p1.strace ../testp1 >../../logs/p1.log 2>&1
cat ../../logs/p1.log
