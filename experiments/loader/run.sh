#!/usr/bin/env bash
# Keep the working tree, installed SDK and published results untouched.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
run=$(mktemp -d "${TMPDIR:-/tmp}/wasm-go-loader.XXXXXXXX")
echo "Loader replay directory: $run"
trap 'echo "Replay failed. Inspect $run/logs" >&2' ERR
mkdir -p "$run"/{logs,work,src/target/experiments/compiler}
cp -R "$here/repro/." "$run/"
mv "$run/probes" "$run/work/lab"
# Copy only the original compiler adapter and fixtures. Detect source drift
# before fetching dependencies or changing any toolchain copy.
(
    cd "$here/../compiler"
    while read -r digest name; do
        cp --parents "$name" "$run/src/target/experiments/compiler/"
    done <"$run/compiler.sha256"
    cd "$run/src/target/experiments/compiler"
    sha256sum --check "$run/compiler.sha256"
)
bash "$run/stages.sh"
echo "Results and build inputs retained in $run"
