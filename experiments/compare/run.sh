#!/bin/sh
set -eu
cd "$(dirname "$0")"
export GOTOOLCHAIN=local GOWORK=off CGO_ENABLED=1 GOGC=100
unset WASM_IR_PATH
[ "$(go env GOVERSION)" = go1.27.5 ] && [ "$(go env GOOS)/$(go env GOARCH)" = linux/amd64 ] || {
  echo "Use Go 1.27.5 on Linux/amd64." >&2
  exit 1
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
ulimit -c 0
mkdir -p replay
cp guest.go.txt "$work/guest.go"
python3 ../compiler/overlay.py "$work" frontend.go.txt
go list -deps -export -buildmode=plugin -f '{{if .Export}}packagefile {{.ImportPath}}={{.Export}}{{end}}' runtime runtime/cgo >"$work/deps.cfg"
go build -pgo=off -buildmode=plugin -overlay "$work/compiler-plugin.json" -o "$work/ircompile.so" cmd/compile
go build -mod=readonly -pgo=off -o "$work/check" .
linker="$(go env GOTOOLDIR)/link"
: > "$work/raw.log"
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
  rm -f "$work/mix.a" "$work/mix.so"
  "$work/check" "$work" "$linker" "$i" >> "$work/raw.log"
done
python3 report.py "$work/raw.log" > replay/summary.txt
cp "$work/raw.log" replay/raw.log
cat replay/summary.txt
if command -v node >/dev/null 2>&1; then
  node control.mjs > replay/v8.txt
  cat replay/v8.txt
fi
