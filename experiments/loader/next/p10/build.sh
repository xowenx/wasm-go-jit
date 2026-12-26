#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
SDK=go source "$LAB/env.sh"
export GOCACHE="$NEXT/cache/ten"
out="$ROOT/artifacts/p10"
w="$NEXT/work/ten"
mkdir -p "$out" "$GOCACHE"
python3 "$ROOT/p10/prepare.py"
cd "$w/app"
if go build -pgo=off -o "$w/nooverlay" . >"$NEXT/logs/stock.log" 2>&1; then
    echo "expected an unavailable facade in stock GOROOT"
    exit 1
fi
grep 'cmd/compile/jitlab' "$NEXT/logs/stock.log"
time go build -pgo=off -overlay "$w/overlay.json" -o "$w/normal" .
go list -overlay "$w/overlay.json" -deps . >"$w/deps"
if grep -E '^(runtime/cgo|plugin)$' "$w/deps"; then exit 1; fi
go build -pgo=off -overlay "$w/overlay.json" -ldflags="-s -w" -o "$w/stripped" .
go version -m "$w/normal"
stat -c '%s %n' "$w"/{normal,stripped}
readelf -d "$w/normal"
grep -E '^cmd/(compile/)?internal/|^cmd/labloader/' "$w/deps" | wc -l
