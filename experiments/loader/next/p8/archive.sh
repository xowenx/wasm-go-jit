#!/usr/bin/env bash
set -euo pipefail
out="$ROOT/artifacts/p8"
mkdir -p "$out"
for name in default off checkmark clobber; do
    gzip -cn "$NEXT/logs/p8-$name.trace" >"$out/p8-$name.trace.gz"
    sed 's/[[:blank:]]*$//' "$NEXT/logs/p8-$name.log" >"$out/$name.log"
done
for name in compiler.asm static.asm escape.log; do
    gzip -cn "$NEXT/logs/p8-$name" >"$out/p8-$name.gz"
done
(cd "$out" && sha256sum p8-*.trace.gz) >"$out/trace.sha256"
