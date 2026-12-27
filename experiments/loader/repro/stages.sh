#!/bin/bash
# A clean replay for the fixed code. Run in a fresh extraction on Linux/amd64.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
ulimit -c 0
unset PYTHONOPTIMIZE SDK WASM_IR_PATH GODEBUG GOFLAGS GOEXPERIMENT GOARCH GOOS GOCOMPILEDEBUG
export GOWORK=off GOGC=100
trap 'echo "Failed at $BASH_SOURCE:$LINENO ($BASH_COMMAND)" >&2' ERR
echo 'Setup · pinned repositories and Go 1.27.5'
bash setup.sh
# Both original 1.27.5 cgo-disabled baseline builds are expected to fail.
echo 'P0 · upstream baselines'
bash p0.sh >logs/baseline-driver.log
grep -q 'build constraints exclude all Go files.*libdl' logs/p0-pk-build.log
grep -q 'build constraints exclude all Go files.*symkind' logs/p0-eh-build.log
bash p0extra.sh >logs/p0extra-driver.log
for mode in baseline nocgo; do test "$(grep -c '^exit=0$' "logs/p0-$mode.log")" -eq 3; done
bash p0community.sh
echo 'P1 · memory loading'
bash p1.sh >logs/p1-driver.log
echo 'P2 · stack growth and recovery'
bash p2.sh
echo 'P3 · GC roots and barriers'
bash p3.sh
bash sizeprobe.sh >logs/sizeprobe.log
echo 'P4 · preemption'
bash p4.sh
bash p4inside.sh >logs/p4inside-driver.log
python3 p4summary.py >logs/p4-summary.txt
echo 'P5 · in-process compiler and 256 archives'
bash p5backend.sh >logs/p5-backend.log 2>&1
bash p5ref.sh >logs/p5-refbuild.log 2>&1
bash p5build.sh >logs/p5-build.log 2>&1
bash p5binary.sh
python3 p5.py >logs/p5-run.log
python3 p5verify.py >logs/p5-verify.log
echo 'P6 · version and memory limits'
bash p6.sh >logs/p6-driver.log
(
    source env.sh
    python3 p6summary.py >logs/p6-summary.log
)
echo 'P7 · controls and memory host'
bash p7control.sh >logs/p7-ctrlbuild.log 2>&1
bash p7build.sh >logs/p7-build.log 2>&1
(
    SDK=go-lab source env.sh
    export GOCACHE="$BASE/cache/p7-memory"
    python3 comparison/rollback.py >logs/p7-guard.log 2>&1
)
node src/target/experiments/compiler/control.mjs >logs/p7-v8.log
node --expose-gc comparison/v8.mjs >>logs/p7-v8.log
echo 'P7 · semantics and process traces'
python3 comparison/driver.py check >logs/p7-check.log
python3 comparison/driver.py smoke >logs/p7-smoke.log
echo 'P7 · 60 pairs'
python3 comparison/driver.py bench >logs/p7-bench.log
python3 comparison/summarize.py >logs/p7-summary.log
echo 'P7 · community controls'
bash comparison/getcontrols.sh >logs/p7-community-versions.log 2>&1
(
    SDK=go source env.sh
    python3 comparison/community.py >logs/p7-community.log 2>&1
)
python3 verify.py
echo 'Completed. Read logs/p7-summary.log, logs/p6-summary.log and the community logs.'
