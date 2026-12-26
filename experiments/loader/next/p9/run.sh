#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
SDK=go-lab source "$LAB/env.sh"
export GOCACHE="$LAB/cache/p7-memory" PYTHONDONTWRITEBYTECODE=1
cd "$LAB"
w="$NEXT/work/nine"
out="$ROOT/artifacts/p9"
mkdir -p "$out"
python3 "$ROOT/p9/build.py" probe
timeout -k 3s 45s "$w/probe" p9 work/lab/p1/missing.a | tee "$out/original.log"
python3 "$ROOT/p9/build.py" repair
timeout -k 3s 90s strace -f -qq -e trace=mmap,munmap,mprotect -o "$NEXT/logs/p9-maps.log" "$w/repair" p9 work/lab/p1/missing.a | tee "$out/repair.log"
timeout -k 3s 90s "$w/repair" p6 "$NEXT/logs/p9-cpu.pprof" >"$out/concurrent.log"
tail -1 "$out/concurrent.log"
python3 "$ROOT/p9/check_calls.py" | tee "$out/calls.txt"
timeout -k 3s 45s "$w/repair" direct work/lab/p1/missing.a | tee "$out/direct.log"
grep -Fxq 'end saw_nil_deref=true recurring=true old=42 new=43' "$out/original.log"
grep -Fxq 'state stage=missing used=1 bytes=8192 filled=1 registered=1 published=1 snap=""' "$out/direct.log"
grep -Fxq 'end saw_nil_deref=false recurring=false old=42 new=43' "$out/direct.log"
gzip -cn "$NEXT/logs/p9-maps.log" >"$out/maps.log.gz"
python3 "$ROOT/p9/build.py" faults
for stage in receipt registered lostpin short; do
    timeout -k 3s 20s "$w/faults" p9 work/lab/p1/missing.a "$stage" | tee "$out/$stage.log"
done
