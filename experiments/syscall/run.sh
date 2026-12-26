#!/bin/sh
set -eu
cd "$(dirname "$0")"
export CGO_ENABLED=0
[ "$(go env GOOS)" = linux ] && [ "$(go env GOARCH)" = amd64 ] || { echo 'Linux/amd64 only'; exit 1; }
ulimit -c 0
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
mkdir -p "$out/stable" "$out/pr" rerun
for m in stable pr; do
  cp "$m/go.mod" "$m/go.sum" experiment.go "$out/$m/"
done
cp bracket.go.txt "$out/"
(
 cd "$out/stable"
 go mod vendor
 go build -mod=vendor -o ../stable-bin .
 w=vendor/github.com/tetratelabs/wazero/internal/engine/wazevo
 sed -i 's/\bentrypoint(/invokeNative(/g; s/\bafterGoFunctionCallEntrypoint(/resumeNative(/g' "$w/call_engine.go"
 grep -q 'invokeNative(' "$w/call_engine.go"
 grep -q 'resumeNative(' "$w/call_engine.go"
 cp ../bracket.go.txt "$w/sys_transition.go"
 go build -mod=vendor -o ../enter-bin .
 sed 's/runtime\.entersyscall$/runtime.entersyscallblock/' ../bracket.go.txt > "$w/sys_transition.go"
 go build -mod=vendor -o ../block-bin .
)
(cd "$out/pr" && go build -mod=readonly -o ../pr-bin .)
for mode in stable-off enter block pr-off pr-on stable-on; do
 echo "Running $mode"
 bin="$out/${mode%-*}-bin"
 timeout 100 "$bin" "$mode" > "rerun/$mode.txt"
done
python3 summary.py rerun
