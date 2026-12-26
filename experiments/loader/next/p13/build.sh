#!/usr/bin/env bash
source "$(dirname "$0")/../env.sh"
SDK=go-lab source "$LAB/env.sh"
export GOCACHE="$LAB/cache/p7-memory"
cd "$LAB"
python3 "$ROOT/p13/build.py" original
python3 "$ROOT/p13/build.py" bound
