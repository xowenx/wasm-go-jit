export BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
export GOROOT="$BASE/tools/${SDK:-go-pk}" GOCACHE="$BASE/cache/build" GOMODCACHE="$BASE/cache/mod" GOPATH="$BASE/cache/gopath" GOTOOLCHAIN=local
export PATH="$GOROOT/bin:$PATH" CGO_ENABLED=0 GOAMD64=v1 GOMAXPROCS=4 GOENV=off TMPDIR="$BASE/work/tmp" GO111MODULE=on
mkdir -p "$TMPDIR"
ulimit -c 0
