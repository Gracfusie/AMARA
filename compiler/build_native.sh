#!/bin/sh
set -eu

compiler_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
build_dir=${1:-"$compiler_dir/../out/native-build"}
if [ "$#" -gt 0 ]; then
    shift
fi

cmake -S "$compiler_dir/backend/native" -B "$build_dir" -G "Unix Makefiles" \
    -DCMAKE_BUILD_TYPE=Release "$@"
cmake --build "$build_dir" --target amara-compile --parallel "${CMAKE_BUILD_PARALLEL_LEVEL:-4}"
