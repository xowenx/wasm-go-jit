#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
w="$NEXT/work/fourteen"
sdk="$w/sdk"
repo="$ROOT/../../syscall/wasm"
out="$ROOT/artifacts/p14"
mkdir -p "$out" "$sdk" "$w"/{original,trap,home} "$NEXT/community-moonbit"
cd "$NEXT/community-moonbit"
ver="1.0.0-rc3%2B59b6157b9"
archive=moonbit-linux-x86_64.tar.gz
core=core-1.0.0-rc3+59b6157b9.tar.gz
if [[ ! -f "$archive" ]]; then
    curl -fLsS --retry 3 "https://cli.moonbitlang.com/binaries/$ver/$archive" -o "$archive"
fi
if [[ ! -f "$core" ]]; then
    curl -fLsS --retry 3 "https://cli.moonbitlang.com/cores/core-$ver.tar.gz" -o "$core"
fi
echo "578dae6dfa7abb5d2a3e7c5072457daeacfeb0ae025623a987a576d43cc10e74  $archive" | sha256sum -c -
echo "29b5deb23d0deee17dfac59f71a68e74df41d5c6fc3a94a8029a50404c88c5e8  $core" | sha256sum -c -
tar -xzf "$archive" -C "$sdk"
tar -xzf "$core" -C "$sdk/lib"
(
    cd "$sdk/bin"
    sha256sum -c "$ROOT/p14/tools.sha256"
)
chmod +x "$sdk"/bin/* "$sdk/bin/internal/tcc"
unset MOON_HOME MOON_TOOLCHAIN_ROOT
export HOME="$w/home" PATH="$sdk/bin:$PATH"
moon version --all
moon -C "$sdk/lib/core" bundle --warn-list -a --target wasm-gc --quiet
cd "$w"
moon build --help >"$NEXT/logs/moon-help"
for name in original trap; do
    cp "$repo"/{moon.mod,moon.pkg,limits.mbt} "$name/"
    (
        cd "$name"
        echo "fb1699f5db46f7e265b05dfe67d8545e2ede0635f24c1a8fb517b1657a372498  limits.mbt" | sha256sum -c -
    )
done
