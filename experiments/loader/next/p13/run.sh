#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
bash "$ROOT/p13/build.sh" >"$NEXT/logs/p13-build.log" 2>&1
python3 "$ROOT/p13/experiment.py"
python3 "$ROOT/p13/summary.py" | tee "$ROOT/artifacts/p13/summary.txt"
