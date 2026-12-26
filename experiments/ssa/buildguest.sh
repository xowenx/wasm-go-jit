#!/bin/sh
set -eu
OUT=$(cd "$1" && pwd)
kind=$2
src=${3:-"$PWD/nodes.wasm"}
export SSA_WASM_INPUT="$src" SSA_COMPILER="$OUT/directcompile"
export GOSSADIR="$OUT/$kind"
export GOSSAFUNC=Probe
mkdir -p "$GOSSADIR"
tag=$(mktemp -d "$OUT/guest.XXXXXXXX")
rmdir "$tag"
# Force a fresh action only for this guest. The Go build cache does not know
# about the extra .wasm input or changes to an experimental compiler.
flags="example.org/wasmbackend/guest=-S -d=wb,ssa/check/on,ssa/opt/dump=Burn,ssa/opt/dump=Probe,ssa/writebarrier/dump=Probe,ssa/regalloc/dump=Probe -trimpath=$tag"
case $kind in
 plugin) export CGO_ENABLED=1; set -- -buildmode=plugin -o "$OUT/nodes.so";;
 static|changed) export CGO_ENABLED=0; set -- -tags=wasmstatic -o "$OUT/$kind.bin";;
 *) exit 1;;
esac
go build "$@" -toolexec "/bin/sh '$PWD/toolexec.sh'" -gcflags="$flags" ./guest >"$GOSSADIR/compiler.log" 2>&1 || { head -c 1800 "$GOSSADIR/compiler.log"; exit 1; }
grep 'WASMGC-SSA' "$GOSSADIR/compiler.log"
