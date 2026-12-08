#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/ggvenv/bin/python}"
MAIN_PY="$ROOT_DIR/software/main.py"
OUT_ROOT="${OUT_ROOT:-$ROOT_DIR/software/out/sampling_test_suite_3backends}"

# 3 backends (directly editable)
CFG_CPU_SEQ="${CFG_CPU_SEQ:-$ROOT_DIR/software/configs/example_basic_long_sampling_seq.json}"
CFG_CPU_CHR="${CFG_CPU_CHR:-$ROOT_DIR/software/configs/example_basic_long_sampling_chr.json}"
CFG_GPU_CHR="${CFG_GPU_CHR:-$ROOT_DIR/software/configs/example_basic_long_sampling_gpu_chr.json}"

# Software sampling workloads
declare -a CASES=(
  "color_myciel6|$ROOT_DIR/compiler/frontend_gen/color_myciel6_potts.ggir"
  "color_queen13_13|$ROOT_DIR/compiler/frontend_gen/color_queen13_13_potts.ggir"
  "mesh_n16_l3|$ROOT_DIR/compiler/frontend_gen/mesh_n16_l3.ggir|$ROOT_DIR/compiler/frontend_gen_legacy/mesh_n16_l3.ggir"
  "mesh_n64_l4|$ROOT_DIR/compiler/frontend_gen/mesh_n64_l4.ggir"
  "3sat_uf20-01|$ROOT_DIR/compiler/frontend_gen/3sat_uf20-01.ggir"
  "3sat_uf50-01|$ROOT_DIR/compiler/frontend_gen/3sat_uf50-01.ggir"
  "3sat_uf100-01|$ROOT_DIR/compiler/frontend_gen/3sat_uf100-01.ggir"
  "maxcut_G49|$ROOT_DIR/compiler/frontend_gen/maxcut_G49.ggir"
)

# Backend tag -> config path
# Format: backend_tag|config_path
declare -a BACKENDS=(
  "cpu_seq|$CFG_CPU_SEQ"
  "cpu_chr|$CFG_CPU_CHR"
  "gpu_chr|$CFG_GPU_CHR"
)

mkdir -p "$OUT_ROOT"
SUMMARY_CSV="$OUT_ROOT/summary.csv"
echo "case,backend,status,model_path,config_path,final_energy,throughput,wall_seconds,log_path" > "$SUMMARY_CSV"

if [[ ! -x "$PYTHON_BIN" ]]; then
  echo "[ERROR] Python not found or not executable: $PYTHON_BIN" >&2
  exit 1
fi

if [[ ! -f "$MAIN_PY" ]]; then
  echo "[ERROR] main.py not found: $MAIN_PY" >&2
  exit 1
fi

pick_model_path() {
  local primary="$1"
  local fallback="$2"

  if [[ -n "$primary" && -f "$primary" ]]; then
    echo "$primary"
    return 0
  fi
  if [[ -n "$fallback" && -f "$fallback" ]]; then
    echo "$fallback"
    return 0
  fi
  echo ""
}

for case_item in "${CASES[@]}"; do
  IFS='|' read -r case_name model_primary model_fallback <<< "$case_item"

  model_path="$(pick_model_path "$model_primary" "$model_fallback")"
  if [[ -z "$model_path" ]]; then
    echo "[WARN] Skip case=${case_name}: model not found"
    echo "       primary : $model_primary"
    echo "       fallback: ${model_fallback:-N/A}"
    for backend_item in "${BACKENDS[@]}"; do
      IFS='|' read -r backend_tag backend_cfg <<< "$backend_item"
      echo "${case_name},${backend_tag},SKIP_MODEL_NOT_FOUND,${model_primary},${backend_cfg},N/A,N/A,N/A,N/A" >> "$SUMMARY_CSV"
    done
    continue
  fi

  for backend_item in "${BACKENDS[@]}"; do
    IFS='|' read -r backend_tag backend_cfg <<< "$backend_item"

    if [[ ! -f "$backend_cfg" ]]; then
      echo "[WARN] Skip case=${case_name}, backend=${backend_tag}: config not found: $backend_cfg"
      echo "${case_name},${backend_tag},SKIP_CONFIG_NOT_FOUND,${model_path},${backend_cfg},N/A,N/A,N/A,N/A" >> "$SUMMARY_CSV"
      continue
    fi

    run_dir="$OUT_ROOT/$case_name/$backend_tag"
    mkdir -p "$run_dir"
    log_file="$run_dir/run.log"

    echo ""
    echo "===== case=${case_name}, backend=${backend_tag} ====="
    echo "model : $model_path"
    echo "config: $backend_cfg"

    status="PASS"
    if (
      cd "$ROOT_DIR/software" &&
      /usr/bin/time -f "wall_seconds=%e" \
        "$PYTHON_BIN" "$MAIN_PY" "$model_path" "$backend_cfg"
    ) 2>&1 | tee "$log_file"; then
      :
    else
      status="FAIL"
    fi

    throughput="$(grep -m1 'Throughput:' "$log_file" | sed 's/^.*Throughput: //' || true)"
    final_energy="$(grep -m1 '^Final energy:' "$log_file" | awk '{print $3}' || true)"
    wall_seconds="$(grep -m1 'wall_seconds=' "$log_file" | cut -d'=' -f2 || true)"

    echo "${case_name},${backend_tag},${status},${model_path},${backend_cfg},${final_energy:-N/A},\"${throughput:-N/A}\",${wall_seconds:-N/A},${log_file}" >> "$SUMMARY_CSV"
  done
done

echo ""
echo "===== Finished ====="
echo "Summary: $SUMMARY_CSV"
column -s, -t "$SUMMARY_CSV" || true
