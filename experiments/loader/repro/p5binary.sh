#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go-lab source env.sh
go list -deps cmd/compile >logs/p5-deps.txt
{
    go version -m work/testlab
    stat -c '%s %n' work/testlab
    go tool nm work/testlab | grep -E 'cmd/compile/internal/(ssa.Compile|gc.Main)|cmd/labloader/link.(Load|ReadMemory)$|plugin\.Open|runtime\.cgo_init|main.Compile$' | head -18
    readelf -l work/testlab | grep -e 'Type' -e 'INTERP' -e 'DYNAMIC' || :
    readelf -d work/testlab | head -3
} >logs/p5-binary.log
if grep -E '^(plugin|runtime/cgo)$' logs/p5-deps.txt; then
    echo "Unexpected dependency in the candidate" >&2
    exit 1
fi
