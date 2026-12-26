#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
bash "$ROOT/p11/build.sh" >"$NEXT/logs/p11-build.log" 2>&1
python3 "$ROOT/p11/experiment.py"
python3 "$ROOT/p11/summary.py" | tee "$ROOT/artifacts/p11/summary.txt"
gzip -cn "$NEXT/logs/p11-hosts.log" >"$ROOT/artifacts/p11/hosts.log.gz"
