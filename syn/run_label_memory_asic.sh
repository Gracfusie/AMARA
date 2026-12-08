#!/usr/bin/env bash
# Usage: run_label_memory_asic.sh BLOCKS NEW_BUILD_DIRECTORY [--elaborate-only]
set -euo pipefail
if [[ $# -lt 2 || $# -gt 3 ]]; then
    echo "Usage: $0 {2|4|8|16|32} NEW_BUILD_DIRECTORY [--elaborate-only]" >&2
    exit 2
fi
case "$1" in 2|4|8|16|32) ;; *) echo "Unsupported block count: $1" >&2; exit 2 ;; esac
export AMARA_BLOCKS=$1
if [[ -n ${3:-} ]]; then
    [[ $3 == --elaborate-only ]] || exit 2
    export AMARA_ELAB_ONLY=1
fi
export AMARA_RTL_ROOT=$(cd "$(dirname "$0")/.." && pwd)
: "${GGG_TARGET_LIBRARY:?point GGG_TARGET_LIBRARY at a licensed standard-cell database}"
GGG_TARGET_LIBRARY=$(realpath -e "$GGG_TARGET_LIBRARY")
export GGG_TARGET_LIBRARY
if [[ -n ${AMARA_SOURCE_ROOT:-} ]]; then
    AMARA_SOURCE_ROOT=$(realpath -e "$AMARA_SOURCE_ROOT")
    export AMARA_SOURCE_ROOT
fi
mkdir -p "$(dirname "$2")"
mkdir "$2"
cd "$2"
dc_shell -f "$AMARA_RTL_ROOT/syn/label_memory_asic.tcl" > dc.log 2>&1
if grep -Eq '^(Fatal|Error):' dc.log; then
    grep -Em 5 '^(Fatal|Error):' dc.log >&2
    exit 1
fi
grep -E '^AMARA_MEMORY_COUNT [0-9]+ expected [0-9]+$' dc.log
if [[ ${AMARA_ELAB_ONLY:-0} != 1 ]]; then
    grep -qx AMARA_MAPPED dc.log
    grep -F 'Total cell area:' area.rpt
    grep -m1 'slack (' timing.rpt
fi
