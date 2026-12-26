#!/bin/bash
set -eu
cd "$(dirname "$0")"
SDK=go source env.sh
cd src/backend
git rev-parse HEAD
go version
timeout -k 2s 240s go test -count=1 -v -run '^TestCompile(SourceAndDependency|ErrorsAndCancellation|DiagnosticPosition)$' ./compiler
