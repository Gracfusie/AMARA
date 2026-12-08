#!/usr/bin/env bash
set -euo pipefail

# Wrapper script to run `color_to_ir.py` over all .col files in a dataset directory.
#
# Usage:
#   ./color_to_ir.sh [output_dir]

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR" || { echo "failed to cd $SCRIPT_DIR"; exit 1; }

OUTPUT_DIR="${1:-../frontend_gen}"
DATASET_DIR="../../app/COLOR"

mkdir -p "$OUTPUT_DIR"

if [ ! -d "$DATASET_DIR" ]; then
  echo "Dataset directory does not exist: $DATASET_DIR" >&2
  exit 1
fi

found_any=0
for f in "$DATASET_DIR"/*.col; do
  [ -e "$f" ] || continue
  found_any=1
  base="$(basename "$f")"
  echo "Processing: $base"
  python color_to_ir.py "$OUTPUT_DIR" "$base"
done

if [ "$found_any" -eq 0 ]; then
  echo "No .col files found in: $DATASET_DIR" >&2
  exit 1
fi

echo "Done. Outputs generated under: $OUTPUT_DIR"
