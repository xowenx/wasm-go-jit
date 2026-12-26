#!/bin/bash
set -eu
cd "$(dirname "$0")"/..
get_snapshot() {
    local name="$1" repo="$2" ref="$3" sha="$4"
    if [ ! -e "src/$name" ]; then
        git init -q --object-format=sha1 "src/$name"
        git -C "src/$name" fetch -q --depth=1 "https://github.com/$repo.git" "$ref"
        git -C "src/$name" checkout -q --detach FETCH_HEAD
    fi
    git -C "src/$name" show -s --format='%H %cI %s'
    test "$(git -C "src/$name" rev-parse HEAD)" = "$sha"
}
get_snapshot wazero wazero/wazero 2ab480b55fa408d6b35df97fe32a60d08bd6e201 2ab480b55fa408d6b35df97fe32a60d08bd6e201
get_snapshot wgc achille-roussel/wazero d50c79c09032f4d1f456ec8f70eba652c115a17e d50c79c09032f4d1f456ec8f70eba652c115a17e
get_snapshot quick go-quickjs/go-quickjs 2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454 2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454
