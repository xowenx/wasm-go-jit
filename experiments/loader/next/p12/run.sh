#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
bash "$ROOT/p12/build.sh" >"$NEXT/logs/p12-build.log" 2>&1
python3 "$ROOT/p12/experiment.py"
python3 "$ROOT/p12/summary.py" | tee "$ROOT/artifacts/p12/summary.txt"
