#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
bash "$ROOT/p14/setup.sh" >"$NEXT/logs/p14-setup.log" 2>&1
bash "$ROOT/p14/modules.sh"
python3 "$ROOT/p14/cases.py"
SDK=go-lab source "$LAB/env.sh"
GOCACHE="$LAB/cache/p7-memory" python3 "$ROOT/p14/frontend.py"
SDK=go source "$LAB/env.sh"
python3 "$ROOT/p14/go.py"
python3 "$ROOT/p14/experiment.py"
python3 "$ROOT/p14/summary.py" | tee "$ROOT/artifacts/p14/summary.txt"
gzip -cn "$NEXT/logs/p14-hosts.log" >"$ROOT/artifacts/p14/hosts.log.gz"
bash "$ROOT/p14/linear.sh"
python3 "$ROOT/p14/series.py" "$ROOT/artifacts/p14" --measure
