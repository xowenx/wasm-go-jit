#!/bin/bash
set -eu
cd "$(dirname "$0")"
source ./env.sh
for d in pk eh; do
    (
        set -x
        test ! -e tools/go-$d && cp -a tools/go tools/go-$d
        test -d tools/go-$d/src/cmd/objfile || cp -r tools/go-$d/src/cmd/internal tools/go-$d/src/cmd/objfile
        git -C src/$d rev-parse HEAD
        git -C src/$d status --short
        git -C src/$d log -1 --format='%ci %s'
        GOROOT="$BASE/tools/go-$d" "$BASE/tools/go-$d/bin/go" env -json GOVERSION GOOS GOARCH GOAMD64 CGO_ENABLED GOROOT GOTOOLCHAIN GOEXPERIMENT GOFLAGS GOMAXPROCS
    ) >logs/p0-$d-setup.log 2>&1
    mkdir -p work/$d
done
(
    set -ex
    cd src/pk
    go build -o "$BASE/work/pk/loader" github.com/pkujhd/goloader/examples/loader
    go version -m "$BASE/work/pk/loader"
    for f in const base gctest; do
        file="$PWD/examples/$f/$f.go"
        go list -export -deps -f '{{if .Export}}packagefile {{.ImportPath}}={{.Export}}{{end}}' "$file" >"$BASE/work/pk/$f.cfg"
        go tool compile -importcfg "$BASE/work/pk/$f.cfg" -o "$BASE/work/pk/$f.o" "$file"
        timeout -k 2s 20s "$BASE/work/pk/loader" -o "$BASE/work/pk/$f.o" -run main.main
        echo "exit=$?"
    done
) >logs/p0-pk-build.log 2>&1 &
pkjob=$!
(
    SDK=go-eh source ./env.sh
    set +e
    set -x
    cd src/eh
    go build .
    echo "root exit=$?"
    cd jit
    go build -o "$BASE/work/eh/patchgc" ./patchgc
    echo "patchgc build exit=$?"
    if [ -x "$BASE/work/eh/patchgc" ]; then
        timeout 180s "$BASE/work/eh/patchgc"
        echo "patchgc exit=$?"
    fi
    go test -c -o "$BASE/work/eh/jit.test" .
    echo "jit test build exit=$?"
) >logs/p0-eh-build.log 2>&1 &
ehjob=$!
wait "$pkjob" || echo "pkujhd exit=$?"
wait "$ehjob" || echo "eh-steve exit=$?"
cat logs/p0-*.log
