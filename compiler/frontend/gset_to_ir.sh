#!/usr/bin/env bash
set -euo pipefail

# Wrapper script to run the Python `gset_to_ir.py` over all files
# in the same directory as a provided example. If no argument is
# provided, defaults to ../../app/Gset.
# Usage: ./gset_to_ir.sh [example_path_or_dir]

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR" || { echo "failed to cd $SCRIPT_DIR"; exit 1; }

if [ "$#" -eq 0 ]; then
  EXAMPLE_PATH="../../app/Gset"
else
  EXAMPLE_PATH="$1"
fi

# If the provided path is a directory, use it directly; otherwise use its parent
if [ -d "$EXAMPLE_PATH" ]; then
  PARENT_DIR="$EXAMPLE_PATH"
else
  PARENT_DIR=$(dirname "$EXAMPLE_PATH")
fi

mkdir -p ../frontend_gen

for f in "$PARENT_DIR"/*; do
  [ -e "$f" ] || continue
  base=$(basename "$f")
  name="${base%.*}"
  out="../frontend_gen/maxcut_${name}.ggir"
  echo "Processing: $f -> $out"
  python gset_to_ir.py "$f" "$out"
done

exit 0
