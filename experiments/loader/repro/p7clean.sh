#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go-lab source env.sh
export GOGC=100 GOWORK=off GOCACHE="$BASE/cache/p7-final-clean"
mkdir -p "$GOCACHE"
echo "Go cache before"
du -sh "$GOCACHE"
python3 comparison/timed.py memory-final go build -pgo=off -o "$BASE/work/test7clean" cmd/compile
stat -c '%s %n' work/test7clean
sha256sum work/test7 work/test7clean
cmp work/test7 work/test7clean
du -sh "$GOCACHE"
