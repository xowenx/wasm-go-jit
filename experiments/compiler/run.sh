#!/bin/sh
set -eu
cd "$(dirname "$0")"
export GOTOOLCHAIN=local CGO_ENABLED=1 GOWORK=off GOGC=100
unset WASM_IR_PATH
[ "$(go env GOVERSION)" = go1.27.5 ] && [ "$(go env GOOS)/$(go env GOARCH)" = linux/amd64 ] || {
  echo "This lab targets Go 1.27.5 on linux/amd64." >&2
  exit 1
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
out=$PWD/replay
mkdir -p "$out"
ulimit -c 0
cp probe_linkname.go.txt "$work/probe_linkname.go"
if go build -o "$work/probe" "$work/probe_linkname.go" > "$out/linkname.log" 2>&1; then
  echo "Expected a missing compiler symbol in an ordinary host" >&2
  exit 1
fi
grep -F 'cmd/compile/internal/ssa.Compile not defined' "$out/linkname.log"
python3 overlay.py "$work"
gofmt -w "$work/unified.go"
go build -overlay "$work/overlay.json" -o "$work/ircompile" cmd/compile
# Disable cmd/compile's own default PGO profile to match the host's dependencies.
go build -pgo=off -buildmode=plugin -overlay "$work/compiler-plugin.json" -o "$work/ircompile.so" cmd/compile
go list -deps -export -buildmode=plugin -f '{{if .Export}}packagefile {{.ImportPath}}={{.Export}}{{end}}' runtime runtime/cgo >"$work/deps.cfg"
go build -pgo=off -o "$work/host" ./host
go build -pgo=off -o "$work/sweep" ./sweep
cp guest.go.txt "$work/guest.go"
linker="$(go env GOTOOLDIR)/link"
go tool nm "$work/host" > "$work/host.sym"
go tool nm "$work/ircompile" > "$work/compiler.sym"
{
  for target in host compiler; do
    echo "$target"
    grep -E 'cmd/compile/internal/(escape.Funcs|ssa.Compile|gc.Main)$' "$work/$target.sym" || echo '(no matches)'
  done
} > "$out/symbols.log"
runhost() {
  mode=$1
  dir=$2
  log=$3
  mkdir -p "$dir"
  rm -f "$work"/m*.a "$work"/m*.so "$work"/m*.wasm
  "$work/host" "$work" "$linker" "$dir" "$mode" > "$log" 2>&1 || { cat "$log"; exit 1; }
}
runhost normal "$out" "$out/run.log"
runhost noinline "$out/noinline" "$out/noinline-run.log"
: > "$out/timing.log"
: > "$out/inproc.log"
for i in 1 2 3 4 5 6 7; do
  runhost timing "$out" "$work/timing.log"
  cat "$work/timing.log" >> "$out/timing.log"
  runhost inproc "$out" "$work/inproc.log"
  cat "$work/inproc.log" >> "$out/inproc.log"
done
cat "$work/inproc.log"
python3 compare.py "$work" > "$out/compare.log"
cat "$out/compare.log"
"$work/sweep" "$work" > "$out/sweep.log" 2> "$work/sweep.err" || { tail -50 "$work/sweep.err"; exit 1; }
cat "$out/sweep.log"
if command -v node >/dev/null 2>&1 && node -e 'process.exit(+process.versions.node.split(".")[0]>=24?0:1)'; then
  node control.mjs > "$out/v8.log"
  cat "$out/v8.log"
else
  rm -f "$out/v8.log"
  echo "Skipping optional V8 control. Use Node.js 24+ for control.mjs."
fi
python3 report.py "$out" > "$out/summary.txt"
cat "$out/summary.txt"
