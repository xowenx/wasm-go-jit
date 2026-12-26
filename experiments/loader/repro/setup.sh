#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
test "$(uname -s)-$(uname -m)" = Linux-x86_64
for command in python3 git curl tar timeout strace readelf sha256sum gcc node; do command -v "$command" >/dev/null; done
test -d work/lab || {
    echo "Start with bash experiments/loader/run.sh" >&2
    exit 1
}
mkdir -p logs tools src work/tmp
root=$PWD
getrepo() {
    local dir="$1" repo="$2" revision="$3"
    if [ ! -d "src/$dir/.git" ]; then
        git init -q --object-format=sha1 "src/$dir"
        git -C "src/$dir" fetch --depth=1 "https://github.com/$repo.git" "$revision"
        git -C "src/$dir" checkout -q --detach FETCH_HEAD
    fi
    test "$(git -C "src/$dir" rev-parse HEAD)" = "$revision"
    test -z "$(git -C "src/$dir" status --porcelain)"
    git -C "src/$dir" show -s --format='%H %cI %s'
}
getrepo sonic bytedance/sonic 02863a8a9d090946eff1370497963cbb2959c905
getrepo pk pkujhd/goloader 597f583be1faa4efd9ed8df8d12a56630838af1a
getrepo eh eh-steve/goloader 90ff3cfdae399da8dd0c3291ec791113d297953f
getrepo hotgraft hamdiwanis/hotgraft 886d4d69ef60d8c220b189aab8f1fc27a137ba8c
getrepo backend zhouguangyuan0718/go-backend-ssa 4c5d86e405c6554b07b6a1b07457d6f3250fc1bd
tgz=tools/go1.27.5.linux-amd64.tar.gz
if [ ! -e "$tgz" ]; then curl --fail --location --silent --show-error --retry 2 -o "$tgz" "https://go.dev/dl/${tgz#tools/}"; fi
echo "174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91  $tgz" | sha256sum -c -
if [ ! -d tools/go ]; then tar -xzf "$tgz" -C tools; fi
tools/go/bin/go version
if [ -e src/p1loader ]; then
    echo "Use a fresh copy for each run." >&2
    exit 1
fi
cp -a src/pk src/p1loader
for diff in p1-loader p2-defer p3-observe p7-sentinel; do
    git -C src/p1loader apply "$root/patches/$diff.patch"
done
