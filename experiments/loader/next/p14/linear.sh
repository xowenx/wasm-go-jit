#!/usr/bin/env bash
# One controlled change to the build target. Keep results out of WasmGC timings.
source "$(dirname "$0")/../env.sh"
w="$NEXT/work/fourteen"
repo="$ROOT/../../syscall/wasm"
unset MOON_HOME MOON_TOOLCHAIN_ROOT
export HOME="$w/home" PATH="$w/sdk/bin:$PATH"
cd "$w"
mkdir -p linear
cp original/{limits.mbt,moon.mod,moon.pkg} linear/
moon -C "$w/sdk/lib/core" bundle --warn-list -a --target wasm --quiet
(cd linear && moon build --target wasm --release --strip)
cp linear/_build/wasm/release/build/limit.wasm linear.wasm
cmp "$repo/limit.wasm" linear.wasm
python3 "$ROOT/p14/linear.py"
