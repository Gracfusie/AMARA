#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/ggvenv/bin/python}"
MAIN_PY="$ROOT_DIR/software/main.py"
COLOR_INFO="${COLOR_INFO:-$ROOT_DIR/software/scripts/color_info.txt}"
FRONTEND_GEN_DIR="${FRONTEND_GEN_DIR:-$ROOT_DIR/compiler/frontend_gen}"
OUT_ROOT="${OUT_ROOT:-$ROOT_DIR/software/out/compare_color_batch}"

# Batch controls
ATTEMPTS="${ATTEMPTS:-30}"
APPS_CSV="${APPS:-}"

# Sampling controls
BACKEND_DEVICE="${BACKEND_DEVICE:-cpu}"
BACKEND_MODE="${BACKEND_MODE:-sequential}"
BURNIN="${BURNIN:-0}"
THIN="${THIN:-1}"
SEED_BASE="${SEED_BASE:-233}"

# Adaptive-stop controls
MAX_SWEEPS="${MAX_SWEEPS:-100000}"
EDGE_VIOL_RATIO="${EDGE_VIOL_RATIO:-0.005}"
EXTRA_SWEEPS_AFTER_THRESHOLD="${EXTRA_SWEEPS_AFTER_THRESHOLD:-100}"

mkdir -p "$OUT_ROOT"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "[ERROR] Python not found or not executable: $PYTHON_BIN" >&2
  exit 1
fi

if [[ ! -f "$MAIN_PY" ]]; then
  echo "[ERROR] main.py not found: $MAIN_PY" >&2
  exit 1
fi

if [[ ! -f "$COLOR_INFO" ]]; then
  echo "[ERROR] color_info.txt not found: $COLOR_INFO" >&2
  exit 1
fi

get_temp_for_app() {
  local app="$1"
  awk -F, -v key="$app" 'NR>1 && $1==key {print $2; exit}' "$COLOR_INFO"
}

list_enabled_apps_from_color_info() {
  awk -F, '
    NR > 1 && NF >= 3 {
      name = $1
      flag = tolower($3)
      gsub(/^[ \t]+|[ \t]+$/, "", name)
      gsub(/^[ \t]+|[ \t]+$/, "", flag)
      if (flag == "1" || flag == "true" || flag == "yes" || flag == "y" || flag == "on" || flag == "run") {
        print name
      }
    }
  ' "$COLOR_INFO"
}

# Build app list: APPS env (comma-separated) > enabled entries in color_info.txt
apps=()
if [[ -n "$APPS_CSV" ]]; then
  IFS=',' read -r -a apps <<< "$APPS_CSV"
else
  mapfile -t apps < <(list_enabled_apps_from_color_info)
fi

if [[ "${#apps[@]}" -eq 0 ]]; then
  echo "[ERROR] No app selected. Set APPS or mark enabled rows in $COLOR_INFO (third column, e.g. en=1)." >&2
  exit 1
fi

summary_file="$OUT_ROOT/summary.csv"
echo "app,attempt,case,sampler,proposal,temperature,sweeps_run,final_energy,throughput,wall_seconds,run_dir" > "$summary_file"

create_config() {
  local cfg_path="$1"
  local sampler_name="$2"
  local proposal_name="$3"
  local temperature="$4"
  local seed="$5"
  local trajectory_dir="$6"

  cat > "$cfg_path" <<EOF
{
  "iterations": ${MAX_SWEEPS},
  "burnin": ${BURNIN},
  "thin": ${THIN},
  "temperature": ${temperature},
  "backend": {
    "device": "${BACKEND_DEVICE}",
    "mode": "${BACKEND_MODE}"
  },
  "sampler": "${sampler_name}",
  "proposal": "${proposal_name}",
  "init": "random",
  "seed": ${seed},
  "probability": false,
  "verbose": false,
  "stats": false,
  "report_interval": 1000,
  "adaptive_stop_enabled": true,
  "edge_viol_ratio": ${EDGE_VIOL_RATIO},
  "extra_sweeps_after_threshold": ${EXTRA_SWEEPS_AFTER_THRESHOLD},
  "max_sweeps": ${MAX_SWEEPS},
  "trajectory_output_dir": "${trajectory_dir}"
}
EOF
}

run_one_case() {
  local app="$1"
  local attempt="$2"
  local case_name="$3"
  local sampler_name="$4"
  local proposal_name="$5"
  local temperature="$6"
  local input_ggir="$7"
  local run_dir="$8"
  local seed="$9"

  mkdir -p "$run_dir"

  local cfg="$run_dir/config.json"
  local log="$run_dir/run.log"

  create_config "$cfg" "$sampler_name" "$proposal_name" "$temperature" "$seed" "$run_dir"

  echo ""
  echo "===== app=${app} attempt=${attempt} case=${case_name} ====="
  echo "input=${input_ggir}"
  echo "temperature=${temperature}"
  echo "backend=${BACKEND_DEVICE}.${BACKEND_MODE}"

  /usr/bin/time -f "wall_seconds=%e" \
    "$PYTHON_BIN" "$MAIN_PY" "$input_ggir" "$cfg" 2>&1 | tee "$log"

  local throughput final_energy wall_seconds traj_csv sweeps_run
  throughput="$(grep -m1 'Throughput:' "$log" | sed 's/^.*Throughput: //')"
  final_energy="$(grep -m1 '^Final energy:' "$log" | awk '{print $3}')"
  wall_seconds="$(grep -m1 'wall_seconds=' "$log" | cut -d'=' -f2)"

  traj_csv="$(find "$run_dir" -maxdepth 1 -type f -name '*_trajectory.csv' ! -name '*_thin.csv' | head -n1)"
  if [[ -n "$traj_csv" ]]; then
    sweeps_run=$(( $(wc -l < "$traj_csv") - 1 ))
  else
    sweeps_run="N/A"
  fi

  echo "${app},${attempt},${case_name},${sampler_name},${proposal_name},${temperature},${sweeps_run},${final_energy:-N/A},"\
"\"${throughput:-N/A}\",${wall_seconds:-N/A},${run_dir}" >> "$summary_file"
}

for app_idx in "${!apps[@]}"; do
  app="${apps[$app_idx]}"
  input_ggir="$FRONTEND_GEN_DIR/color_${app}_potts.ggir"

  if [[ ! -f "$input_ggir" ]]; then
    echo "[WARN] Skip app=${app}, file not found: $input_ggir" >&2
    continue
  fi

  temperature="$(get_temp_for_app "$app")"
  if [[ -z "$temperature" ]]; then
    echo "[WARN] Skip app=${app}, temperature not found in $COLOR_INFO" >&2
    continue
  fi

  for attempt in $(seq 1 "$ATTEMPTS"); do
    attempt_dir="$OUT_ROOT/$app/attempt_$(printf '%02d' "$attempt")"

    seed_gibbs=$((SEED_BASE + app_idx * 1000 + attempt * 100 + 1))
    seed_bitflip=$((SEED_BASE + app_idx * 1000 + attempt * 100 + 2))
    seed_adjacent=$((SEED_BASE + app_idx * 1000 + attempt * 100 + 3))

    run_one_case "$app" "$attempt" "gibbs" "gibbs" "bit_flip" "$temperature" "$input_ggir" "$attempt_dir/gibbs" "$seed_gibbs"
    run_one_case "$app" "$attempt" "bitflip" "glauber_bit_flip" "bit_flip" "$temperature" "$input_ggir" "$attempt_dir/bitflip" "$seed_bitflip"
    run_one_case "$app" "$attempt" "adjacent" "glauber_adjacent" "adjacent" "$temperature" "$input_ggir" "$attempt_dir/adjacent" "$seed_adjacent"
  done
done

echo ""
echo "===== Batch finished ====="
echo "Summary: $summary_file"
