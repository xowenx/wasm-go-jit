#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
w="$NEXT/work/fourteen"
out="$ROOT/artifacts/p14"
unset MOON_HOME MOON_TOOLCHAIN_ROOT
export HOME="$w/home" PATH="$w/sdk/bin:$PATH"
cd "$w"
cp "$ROOT/p14/trap.mbt.txt" trap/trap.mbt
for mod in original trap; do
    (
        cd "$mod"
        moon build --target wasm-gc --release --strip
    )
    mapfile -t files < <(find "$mod/_build/wasm-gc/release/build" -maxdepth 1 -type f -name '*.wasm')
    test "${#files[@]}" -eq 1
    cp "${files[0]}" "$mod.wasm"
    cp "$mod.wasm" "$out/"
    moon-wasm-opt "$mod.wasm" --all-features --print >"$out/$mod.wat"
done
sha256sum original/{limits.mbt,moon.mod,moon.pkg} trap/trap.mbt original.wasm trap.wasm | tee "$out/inputs.sha256"
wc -c original.wasm trap.wasm
