#!/usr/bin/env bash
# Copy only source inputs. Neither the historical samples nor the checkout are output paths.
set -euo pipefail
umask 077
here=$(cd "$(dirname "$0")" && pwd)
NEXT=$(mktemp -d "${TMPDIR:-/tmp}/wasm-go-next.XXXXXXXX")
NEXT=$(cd "$NEXT" && pwd)
export NEXT PYTHONDONTWRITEBYTECODE=1
unset PYTHONOPTIMIZE
echo "P8-P14 replay directory: $NEXT"
mkdir -p "$NEXT"/{logs,work}
trap 'echo "Replay failed. Inspect $NEXT/logs" >&2' ERR
for tool in bwrap strace readelf node python3 sha256sum timeout gzip; do
    command -v "$tool" >/dev/null || {
        echo "Missing $tool" >&2
        exit 1
    }
done
python3 -c 'import sys; assert sys.version_info >= (3,10) and __debug__'
if [[ -z ${LAB:-} ]]; then
    echo "Preparing a complete P0-P7 baseline"
    bash "$here/../run.sh" | tee "$NEXT/logs/baseline.log"
    LAB=$(sed -n 's/^Loader replay directory: //p' "$NEXT/logs/baseline.log")
fi
LAB=$(cd "$LAB" && pwd)
export LAB
test -x "$LAB/work/test7" && test -s "$LAB/logs/p7-community.log" || {
    echo "LAB must hold a completed P0-P7 replay" >&2
    exit 1
}
echo "Using baseline: $LAB"
target=$NEXT/tree/experiments/loader/next
module=$NEXT/tree/experiments/syscall/wasm
mkdir -p "$target/artifacts" "$module"
cp -R "$here"/{check.py,env.sh,p8,p9,p10,p11,p12,p13,p14} "$target/"
cp "$here/../../syscall/wasm"/{limit.wasm,limits.mbt,moon.mod,moon.pkg} "$module/"
if [[ -n ${MOON_CACHE:-} ]]; then
    mkdir -p "$NEXT/community-moonbit"
    cp "$MOON_CACHE"/{moonbit-linux-x86_64.tar.gz,core-1.0.0-rc3+59b6157b9.tar.gz} "$NEXT/community-moonbit/"
fi
for k in {8..14}; do
    echo "P$k $(date -u +%FT%TZ)"
    bash "$target/p$k/run.sh" >"$NEXT/logs/stage-$k.log" 2>&1
done
python3 "$target/check.py" --replay "$target/artifacts"
(
    SDK=go source "$LAB/env.sh"
    python3 "$target/p8/recheck.py"
)
echo "Results: $target/artifacts"
