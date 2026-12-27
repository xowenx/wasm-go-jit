#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go121/go source ./env.sh
cd src/eh/jit
timeout -k 2s 90s "$BASE/work/eh/jit121.test" -test.v -test.run '^(TestJitPanicRecoveryStackTrace|TestStackMove)$' >"$BASE/logs/p2-eh121.log" 2>&1
