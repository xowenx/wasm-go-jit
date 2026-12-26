#!/bin/sh
set -eu
tool=$1
shift
if [ "${tool##*/}" = compile ] && [ "${TOOLEXEC_IMPORTPATH:-}" = example.org/wasmbackend/guest ]; then
  exec "$SSA_COMPILER" "$@"
fi
exec "$tool" "$@"
