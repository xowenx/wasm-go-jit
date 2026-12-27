#!/usr/bin/env bash
# Run from a checkout with the pinned Go, Node and MoonBit SDK on PATH.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
inputs=$(realpath "${1:?path to programs.sh output}")
work=$(realpath -m "${2:?new work directory}")
mkdir "$work"
out="$work/records"
mkdir -p "$out/build" "$work/guest"
cd "$here"
export CGO_ENABLED=0 GOAMD64=v1 GOENV=off GOWORK=off GOTOOLCHAIN=local
export GOMAXPROCS=4 GOFLAGS= GOEXPERIMENT= PYTHONDONTWRITEBYTECODE=1
unset GOGC GOMEMLIMIT GODEBUG PRODUCTS LAB_DIAGNOSTIC
while read -r key; do unset "$key"; done < <(compgen -e | grep '^WASM_JIT' || true)
(cd "$inputs" && sha256sum --check --quiet "$here/corpus.sha256")
while read -r _ file; do
    node v8.mjs "$inputs/$file"
done < corpus.sha256 > "$out/preflight-v8.jsonl"
node soli.mjs "$inputs" > "$out/soli-v8.jsonl"

cp rules/{moon.mod,moon.pkg,rules.mbt} "$work/guest"
(cd "$work/guest" && moon build --target wasm,wasm-gc --release --frozen)
for target in wasm-gc wasm; do
    mkdir -p "$work/rules/$target"
    cp "$work/guest/_build/$target/release/build/p23rules.wasm" "$work/rules/$target/rules.wasm"
    node v8.mjs "$work/rules/$target/rules.wasm" rules/documents.json
done > "$out/rules-v8.jsonl"
python3 -B scan.py "$inputs" "$work" > "$out/scan.json"
python3 -B build.py "$work"
cp "$work"/build/*.json "$out/build"
python3 -B environment.py "$work" > "$out/environment.json"
for part in smoke dispatch full rules profile cancel full-jit soli-repeat cancel-check; do
    python3 -B measure.py "$inputs" "$work" "$part" "$out/$part.jsonl"
done
python3 -B observe.py "$work" > "$out/refusal.jsonl"
python3 -B series.py "$inputs" "$work" "$out"
python3 -B verify.py "$out" --write
echo "Results in $out"
