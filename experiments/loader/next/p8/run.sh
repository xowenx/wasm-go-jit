#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
dir="$NEXT/work/eight"
mkdir -p "$dir"/{live,probe,common}
cp "$ROOT/p8/live.go.txt" "$dir/live/live.go"
cp "$ROOT/p8/main.go.txt" "$dir/probe/main.go"
cp "$LAB/work/lab/common/load.go" "$dir/common/"
cd "$dir"
sed "s|../../src/p1loader|$LAB/src/p1loader|" "$LAB/work/lab/go.mod" >go.mod
go tool compile -p dyn/live -S -live -o probe/live.a live/live.go >"$NEXT/logs/p8-compiler.asm" 2>&1
go build -gcflags='probe.local/lab/probe=-m=2' -o trial ./probe 2>"$NEXT/logs/p8-escape.log"
go tool objdump -s '^probe.local/lab/live\.(Hold|Drop|Early)$' trial >"$NEXT/logs/p8-static.asm"
export GOMAXPROCS=1
for spec in "default 5" "off 2" "checkmark 2" "clobber 2"; do
    read -r label reps <<<"$spec"
    unset GODEBUG
    case "$label" in
    off) export GODEBUG=asyncpreemptoff=1 ;;
    checkmark) export GODEBUG=gccheckmark=1,clobberfree=1 ;;
    clobber) export GODEBUG=clobberfree=1 ;;
    esac
    file="$NEXT/logs/p8-$label"
    timeout -k 3s 110s ./trial "$reps" 650000000 "$file.trace" >"$file.log" 2>&1
    tail -2 "$file.log"
    GODEBUG= go tool trace -d=parsed "$file.trace" >"$file.events"
done
mkdir -p "$ROOT/artifacts/p8"
python3 "$ROOT/p8/summarize.py" | tee "$ROOT/artifacts/p8/summary.txt"
bash "$ROOT/p8/archive.sh"
