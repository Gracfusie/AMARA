#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/ggvenv/bin/python}"
MAIN_PY="$ROOT_DIR/software/main.py"
INPUT_GGIR="${INPUT_GGIR:-$ROOT_DIR/compiler/frontend_gen/color_myciel7_potts.ggir}"
INPUT_GGIR_ISING="${INPUT_GGIR_ISING:-$ROOT_DIR/compiler/frontend_gen/color_myciel7_ising.ggir}"
OUT_DIR="${OUT_DIR:-$ROOT_DIR/software/out/compare_color_myciel7}"

ITERATIONS="${ITERATIONS:-500}"
BURNIN="${BURNIN:-0}"
THIN="${THIN:-1}"
SEED="${SEED:-233}"
BACKEND_DEVICE="${BACKEND_DEVICE:-cpu}"
BACKEND_MODE="${BACKEND_MODE:-sequential}"

mkdir -p "$OUT_DIR"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "[ERROR] Python not found or not executable: $PYTHON_BIN" >&2
  exit 1
fi

if [[ ! -f "$MAIN_PY" ]]; then
  echo "[ERROR] main.py not found: $MAIN_PY" >&2
  exit 1
fi

if [[ ! -f "$INPUT_GGIR" ]]; then
  echo "[ERROR] GGIR not found: $INPUT_GGIR" >&2
  echo "        You can override with: INPUT_GGIR=/path/to/*.ggir $0" >&2
  exit 1
fi

if [[ ! -f "$INPUT_GGIR_ISING" ]]; then
  echo "[ERROR] Ising GGIR not found: $INPUT_GGIR_ISING" >&2
  echo "        You can override with: INPUT_GGIR_ISING=/path/to/*_ising.ggir $0" >&2
  exit 1
fi

create_config() {
  local cfg_path="$1"
  local sampler_name="$2"
  local proposal_name="$3"

  cat > "$cfg_path" <<EOF
{
  "iterations": ${ITERATIONS},
  "burnin": ${BURNIN},
  "thin": ${THIN},
  "temperature": 0.5,
  "backend": {
    "device": "${BACKEND_DEVICE}",
    "mode": "${BACKEND_MODE}"
  },
  "sampler": "${sampler_name}",
  "proposal": "${proposal_name}",
  "init": "random",
  "seed": ${SEED},
  "probability": false,
  "verbose": false,
  "stats": false,
  "report_interval": 1000000
}
EOF
}

run_case() {
  local case_name="$1"
  local sampler_name="$2"
  local proposal_name="$3"
  local input_ggir="$4"

  local cfg="$OUT_DIR/${case_name}.json"
  local log="$OUT_DIR/${case_name}.log"

  create_config "$cfg" "$sampler_name" "$proposal_name"

  echo ""
  echo "===== Running ${case_name} ====="
  echo "sampler=${sampler_name}, proposal=${proposal_name}, backend=${BACKEND_DEVICE}.${BACKEND_MODE}"
  echo "input=${input_ggir}"
  echo "config=$cfg"

  /usr/bin/time -f "wall_seconds=%e" \
    "$PYTHON_BIN" "$MAIN_PY" "$input_ggir" "$cfg" 2>&1 | tee "$log"
}

run_case "gibbs" "gibbs" "bit_flip" "$INPUT_GGIR"
run_case "bitflip" "glauber_bit_flip" "bit_flip" "$INPUT_GGIR"
run_case "adjacent" "glauber_adjacent" "adjacent" "$INPUT_GGIR"
run_case "gibbs_ising" "gibbs" "bit_flip" "$INPUT_GGIR_ISING"

echo ""
echo "===== Summary ====="
printf "%-10s | %-24s | %-14s | %-12s\n" "case" "throughput" "final_energy" "wall_seconds"
printf -- "--------------------------------------------------------------------------------\n"

for case_name in gibbs bitflip adjacent gibbs_ising; do
  log="$OUT_DIR/${case_name}.log"
  throughput="$(grep -m1 'Throughput:' "$log" | sed 's/^.*Throughput: //')"
  final_energy="$(grep -m1 '^Final energy:' "$log" | awk '{print $3}')"
  wall_seconds="$(grep -m1 'wall_seconds=' "$log" | cut -d'=' -f2)"
  printf "%-10s | %-24s | %-14s | %-12s\n" "$case_name" "${throughput:-N/A}" "${final_energy:-N/A}" "${wall_seconds:-N/A}"
done

echo ""
echo "Outputs saved in: $OUT_DIR"
