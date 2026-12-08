#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BUILD_DIR="$ROOT_DIR/syn/ggg_top_b2_build"
SCRIPT_DIR="$ROOT_DIR/syn"

mkdir -p "$BUILD_DIR"
cd "$BUILD_DIR"

LOG_FILE="$BUILD_DIR/dc_run.log"

dc_shell-xg-t -f "$SCRIPT_DIR/ggg_top_b2_syn.tcl" -x "set_app_var search_path $ROOT_DIR" >"$LOG_FILE" 2>&1

if [[ ! -s "$BUILD_DIR/result/WorkSpace.ddc" || ! -s "$BUILD_DIR/log/area_hier.rpt" || ! -s "$BUILD_DIR/log/power_hier.rpt" ]]; then
    echo "Synthesis failed or reports are incomplete. See: $LOG_FILE"
    tail -n 80 "$LOG_FILE" || true
    exit 1
fi

echo "Done. Reports:"
echo "  $LOG_FILE"
echo "  $BUILD_DIR/log/area.rpt"
echo "  $BUILD_DIR/log/area_hier.rpt"
echo "  $BUILD_DIR/log/power.rpt"
echo "  $BUILD_DIR/log/power_hier.rpt"
echo "  $BUILD_DIR/log/timing.rpt"
