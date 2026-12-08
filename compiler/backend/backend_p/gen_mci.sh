#!/usr/bin/env bash
set -euo pipefail

# python3 -m backend.backend_p.gen_mci <IR_GGIR_FILE> <MCI_DIR_P> <GEN_MCI_CONFIG> <HEX_OUT_DIR> [--only-gl --gl-ir <path>] [--partition-count <N>]

# Usage:
#   ./compiler/backend/backend_p/gen_mci.sh <IR_GGIR_FILE> <NAME> [GEN_MCI_CONFIG] [--only-gl --gl-ir <path>] [--partition-count <N>]
# Example:
#   ./compiler/backend/backend_p/gen_mci.sh ./frontend_gen/color_myciel6_potts.ggir color_myciel6 ./config/gen_mci_config.txt
#   ./compiler/backend/backend_p/gen_mci.sh ./frontend_gen/color_myciel6_potts.ggir color_myciel6 ./config/gen_mci_config.txt --only-gl --gl-ir ./frontend_gen/color_myciel6_gl.ggir
#   ./compiler/backend/backend_p/gen_mci.sh ./frontend_gen/color_myciel6_potts.ggir color_myciel6 ./config/gen_mci_config.txt --partition-count 8

# Optional manual partition override (positive integer).
# Priority: --partition-count > PARTITION_COUNT > estimate/fixed logic.
# Do not set when PARTITIONING_ALGORITHM = 5 (manual mapping mode).
# PARTITION_COUNT = 8

if [[ $# -lt 2 ]]; then
	echo "Usage: $0 <IR_GGIR_FILE> <NAME> [GEN_MCI_CONFIG] [--only-gl --gl-ir <path>] [--partition-count <N>]" >&2
	exit 1
fi

IR_GGIR_FILE="$1"
NAME="$2"
GEN_MCI_CONFIG="${3:-./config/gen_mci_config.txt}"

MCI_DIR_P=./backend_gen/"$NAME"
HEX_OUT_DIR=../sim/hex/"$NAME"

EXTRA_ARGS=()
if [[ $# -gt 3 ]]; then
	shift 3
	EXTRA_ARGS=("$@")
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../../../" && pwd)"

PYTHON_BIN="${PYTHON_BIN:-python3}"
if [[ -n "${VIRTUAL_ENV:-}" && -x "$VIRTUAL_ENV/bin/python" ]]; then
	PYTHON_BIN="$VIRTUAL_ENV/bin/python"
elif [[ -x "$ROOT_DIR/ggvenv/bin/python" ]]; then
	PYTHON_BIN="$ROOT_DIR/ggvenv/bin/python"
fi

cd "$ROOT_DIR/compiler"
"$PYTHON_BIN" -m backend.backend_p.gen_mci "$IR_GGIR_FILE" "$MCI_DIR_P" "$GEN_MCI_CONFIG" "$HEX_OUT_DIR" "${EXTRA_ARGS[@]}"