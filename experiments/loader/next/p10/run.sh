#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
SDK=go source "$LAB/env.sh"
bash "$ROOT/p10/build.sh" >"$NEXT/logs/p10-build.log" 2>&1
python3 "$ROOT/p10/oracle.py"
python3 "$ROOT/p10/verify.py" | tee "$ROOT/artifacts/p10/summary.txt"
