#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
SDK=go source "$LAB/env.sh"
export GOCACHE="$NEXT/cache/ten"
w="$NEXT/work/eleven"
python3 "$ROOT/p11/prepare.py"
cd "$w/app"
go build -pgo=off -overlay "$w/overlay.json" -o "$w/host" .
"$w/host" index "$w/host.idx"
pin=$(sha256sum "$w/host.idx" | cut -d' ' -f1)
LAB_MODE=full LAB_INDEX="$w/host.idx" LAB_PIN="$pin" LAB_AUDIT=1 "$w/host" api
go build -pgo=off -buildmode=pie -overlay "$w/overlay.json" -o "$w/pie" .
"$w/pie" index "$w/pie.idx"
