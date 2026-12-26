#!/bin/bash
set -eu
cd "$(dirname "$0")"
source ./env.sh
if [ ! -d src/probe ]; then cp -a src/pk src/probe; fi
sed -i '1i//go:build cgo\n' src/probe/link/addcgosymbol.go
cat >src/probe/link/nocgo.go <<'GO'
//go:build !cgo

package link

import "fmt"

func (linker *Linker) AddCgoSymbols(symPtr map[string]uintptr) error {
 if len(linker.CgoImportMap) != 0 {
  return fmt.Errorf("cgo imports not supported in this probe")
 }
 return nil
}
GO
gofmt -w src/probe/link/nocgo.go
for row in '1 pk baseline' '0 probe nocgo'; do
    read -r CGO_ENABLED name variant <<<"$row"
    export CGO_ENABLED
    mkdir -p "work/$variant"
    (
        set -ex
        cd src/$name
        echo CGO_ENABLED=$CGO_ENABLED
        git status --short
        output="$BASE/work/$variant"
        go build -o "$output/loader" github.com/pkujhd/goloader/examples/loader
        go version -m "$output/loader"
        for f in const base gctest; do
            file="$PWD/examples/$f/$f.go"
            go list -export -deps -f '{{if .Export}}packagefile {{.ImportPath}}={{.Export}}{{end}}' "$file" >"$output/$f.cfg"
            go tool compile -importcfg "$output/$f.cfg" -o "$output/$f.o" "$file"
            timeout -k 2s 20s "$output/loader" -o "$output/$f.o" -run main.main
            echo "exit=$?"
        done
    ) >"logs/p0-$variant.log" 2>&1 &
    jobslist="$! ${jobslist:-}"
done
for job in $jobslist; do wait "$job" || echo "failed job=$job exit=$?"; done
cat logs/p0-{baseline,nocgo}.log
