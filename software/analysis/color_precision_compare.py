#!/usr/bin/env python3
"""Run HW precision scan for color workloads.

Quality metric:
- Anneal for 2000 sweeps.
- Use samples from sweeps 1000-2000 by setting burn-in=1000 and thin=100.
- This yields 10 samples per run.
- For each run, compute mean edge-violation count across the 10 samples.
- Repeat each (workload, frac_bits, entry_count) 5 times and report mean quality.
"""

from __future__ import annotations

import argparse
import copy
import csv
import json
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

from color_analysis import setup_color_analysis, get_color_edge_violations


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Scan HW precision settings on color workloads")
    parser.add_argument(
        "--workloads",
        nargs="+",
        default=[
            "color_myciel3_potts.ggir",
            "color_myciel4_potts.ggir",
            "color_myciel5_potts.ggir",
            "color_myciel6_potts.ggir",
            "color_myciel7_potts.ggir",
            "color_queen5_5_potts.ggir",
            "color_queen6_6_potts.ggir",
            "color_cora_potts.ggir",
            "color_citeseer_potts.ggir",
            "color_pubmed_graph_potts.ggir",
        ],
        help="Workload file names under compiler/frontend_gen",
    )
    parser.add_argument(
        "--easy-workloads",
        nargs="+",
        default=[
            "color_myciel3_potts.ggir",
            "color_myciel4_potts.ggir",
            "color_myciel5_potts.ggir",
            "color_myciel6_potts.ggir",
            "color_myciel7_potts.ggir",
        ],
        help="Easy workloads that use short annealing (100 burn-in)",
    )
    parser.add_argument(
        "--frac-bits",
        nargs="+",
        type=int,
        default=[2, 4, 8],
        help="Fixed-point fractional bits to scan",
    )
    parser.add_argument(
        "--entry-count",
        nargs="+",
        type=int,
        default=[4, 16, 64],
        help="Gumbel LUT entry count to scan (must be power of two)",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=5,
        help="Repeat count per (workload, frac_bits, entry_count)",
    )
    parser.add_argument(
        "--tag",
        type=str,
        default=time.strftime("%Y%m%d_%H%M%S"),
        help="Output tag for result files",
    )
    return parser.parse_args()


def load_json(path: Path) -> dict:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def write_json(path: Path, obj: dict) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def run_one(python_exec: Path, software_dir: Path, workload: str, config_path: Path) -> tuple[int, str, str]:
    cmd = [
        str(python_exec),
        "main.py",
        str(Path("..") / "compiler" / "frontend_gen" / workload),
        str(config_path.relative_to(software_dir)),
    ]
    proc = subprocess.run(
        cmd,
        cwd=software_dir,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return proc.returncode, proc.stdout, proc.stderr


def _entry_count_to_u_width(entry_count: int) -> int:
    if entry_count <= 0 or (entry_count & (entry_count - 1)) != 0:
        raise ValueError(f"entry_count must be power-of-two, got {entry_count}")
    return int(math.log2(entry_count)) + 2


def build_hw_variant_configs(hw_base: dict, frac_bits_list: list[int], entry_count_list: list[int], is_easy: bool = False) -> list[tuple[str, dict]]:
    variants: list[tuple[str, dict]] = []
    base = copy.deepcopy(hw_base)

    for frac_bits in frac_bits_list:
        for entry_count in entry_count_list:
            cfg = copy.deepcopy(base)
            cfg["sampler_mode"] = "hw"
            if is_easy:
                cfg["iterations"] = 1000
                cfg["burnin"] = 100
            else:
                cfg["iterations"] = 2000
                cfg["burnin"] = 1000
            cfg["thin"] = 100
            cfg["verbose"] = False

            fix_param = dict(cfg.get("fix_param", {}))
            fix_param["frac_bits"] = int(frac_bits)
            cfg["fix_param"] = fix_param

            u_width = _entry_count_to_u_width(int(entry_count))
            fix_signed = bool(fix_param.get("signed", True))
            fix_int_bits = int(fix_param.get("int_bits", 7))
            g_width = (1 if fix_signed else 0) + fix_int_bits + int(frac_bits)
            cfg["gumbel_param"] = {
                "u_width": int(u_width),
                "entry_count": int(entry_count),
                "g_width": int(g_width),
            }

            variant_name = f"hw_f{frac_bits}_e{entry_count}"
            variants.append((variant_name, cfg))

    return variants


def compute_run_quality(samples_path: Path, input_path: str) -> tuple[float, int]:
    samples = np.load(samples_path)
    if samples.ndim != 2:
        raise ValueError(f"Unexpected sample array shape: {samples.shape}")
    if len(samples) == 0:
        raise ValueError("No samples were collected")

    color_ctx = setup_color_analysis(input_path, int(samples.shape[1]))
    if color_ctx is None:
        raise ValueError(f"COLOR context unavailable for input {input_path}")

    sample_edge_violations = []
    for i in range(samples.shape[0]):
        edge_viol = get_color_edge_violations(samples[i], color_ctx)
        if edge_viol is None:
            raise ValueError("Failed to compute edge violations for sampled state")
        sample_edge_violations.append(int(edge_viol))

    return float(np.mean(sample_edge_violations)), len(sample_edge_violations)


def main() -> int:
    args = parse_args()

    software_dir = Path(__file__).resolve().parents[1]
    repo_root = software_dir.parent
    frontend_gen_dir = repo_root / "compiler" / "frontend_gen"

    hw_cfg_path = software_dir / "configs" / "dev" / "color_hw_fix_gumbel_seq.json"
    hw_base = load_json(hw_cfg_path)
    easy_workloads_set = set(args.easy_workloads)
    variants_easy = build_hw_variant_configs(hw_base, args.frac_bits, args.entry_count, is_easy=True)
    variants_hard = build_hw_variant_configs(hw_base, args.frac_bits, args.entry_count, is_easy=False)

    python_exec = repo_root / "ggvenv" / "bin" / "python"
    if not python_exec.exists():
        print(f"Python executable not found: {python_exec}", file=sys.stderr)
        return 2

    out_root = software_dir / "out" / "precision_compare" / args.tag
    cfg_dir = out_root / "configs"
    log_dir = out_root / "logs"
    samples_dir = out_root / "samples"
    out_root.mkdir(parents=True, exist_ok=True)
    cfg_dir.mkdir(parents=True, exist_ok=True)
    log_dir.mkdir(parents=True, exist_ok=True)
    samples_dir.mkdir(parents=True, exist_ok=True)

    run_rows: list[dict] = []
    grouped_quality: dict[tuple[str, str], list[float]] = {}

    for workload in args.workloads:
        if not (frontend_gen_dir / workload).exists():
            print(f"[skip] workload not found: {workload}")
            continue

        variants = variants_easy if workload in easy_workloads_set else variants_hard
        for variant_name, cfg_template in variants:
            for run_idx in range(args.repeats):
                cfg = copy.deepcopy(cfg_template)
                cfg["seed"] = int(cfg.get("seed", 233)) + run_idx

                sample_out = samples_dir / f"{Path(workload).stem}__{variant_name}__run{run_idx}.npy"
                cfg["output"] = str(sample_out)

                cfg_path = cfg_dir / f"{Path(workload).stem}__{variant_name}__run{run_idx}.json"
                write_json(cfg_path, cfg)

                print(
                    f"[run] workload={workload} variant={variant_name} run={run_idx + 1}/{args.repeats}"
                )
                rc, stdout_text, stderr_text = run_one(python_exec, software_dir, workload, cfg_path)

                log_path = log_dir / f"{Path(workload).stem}__{variant_name}__run{run_idx}.log"
                with log_path.open("w", encoding="utf-8") as f:
                    f.write(stdout_text)
                    if stderr_text:
                        f.write("\n[stderr]\n")
                        f.write(stderr_text)

                mean_edge_viol = None
                sample_count = 0
                if rc == 0 and sample_out.exists():
                    try:
                        input_path = str((Path("..") / "compiler" / "frontend_gen" / workload))
                        mean_edge_viol, sample_count = compute_run_quality(sample_out, input_path)
                        grouped_quality.setdefault((workload, variant_name), []).append(mean_edge_viol)
                    except Exception as exc:
                        stderr_text = (stderr_text or "") + f"\n[quality_error] {exc}"

                frac_bits = int(cfg["fix_param"]["frac_bits"])
                entry_count = int(cfg["gumbel_param"]["entry_count"])
                run_rows.append(
                    {
                        "workload": workload,
                        "variant": variant_name,
                        "frac_bits": frac_bits,
                        "entry_count": entry_count,
                        "run_idx": run_idx,
                        "return_code": rc,
                        "sample_count": sample_count,
                        "mean_edge_viol_10samples": mean_edge_viol,
                        "log_path": str(log_path),
                        "config_path": str(cfg_path),
                        "samples_path": str(sample_out),
                    }
                )

    runs_csv_path = out_root / "color_precision_run_results.csv"
    with runs_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "workload",
                "variant",
                "frac_bits",
                "entry_count",
                "run_idx",
                "return_code",
                "sample_count",
                "mean_edge_viol_10samples",
                "log_path",
                "config_path",
                "samples_path",
            ],
        )
        writer.writeheader()
        writer.writerows(run_rows)

    summary_rows: list[dict] = []
    for workload in sorted({r["workload"] for r in run_rows}):
        workload_rows = [r for r in run_rows if r["workload"] == workload]
        variant_names = sorted({r["variant"] for r in workload_rows})
        for variant in variant_names:
            vruns = [r for r in workload_rows if r["variant"] == variant]
            quality_values = [r["mean_edge_viol_10samples"] for r in vruns if r["mean_edge_viol_10samples"] is not None]
            frac_bits = int(vruns[0]["frac_bits"])
            entry_count = int(vruns[0]["entry_count"])
            summary_rows.append(
                {
                    "workload": workload,
                    "variant": variant,
                    "frac_bits": frac_bits,
                    "entry_count": entry_count,
                    "runs_total": len(vruns),
                    "runs_success": sum(1 for r in vruns if int(r["return_code"]) == 0),
                    "quality_mean_edge_viol": float(np.mean(quality_values)) if quality_values else None,
                    "quality_std_edge_viol": float(np.std(quality_values)) if quality_values else None,
                }
            )

    summary_csv_path = out_root / "color_precision_quality_summary.csv"
    with summary_csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "workload",
                "variant",
                "frac_bits",
                "entry_count",
                "runs_total",
                "runs_success",
                "quality_mean_edge_viol",
                "quality_std_edge_viol",
            ],
        )
        writer.writeheader()
        writer.writerows(summary_rows)

    print("\n[quality summary: lower is better]")
    for row in summary_rows:
        qmean = row["quality_mean_edge_viol"]
        qstd = row["quality_std_edge_viol"]
        qmean_str = "NA" if qmean is None else f"{qmean:.3f}"
        qstd_str = "NA" if qstd is None else f"{qstd:.3f}"
        print(
            f"  {row['workload']} {row['variant']}: "
            f"mean={qmean_str}, std={qstd_str}, success={row['runs_success']}/{row['runs_total']}"
        )

    print("\n[done]")
    print(f"Run CSV: {runs_csv_path}")
    print(f"Summary CSV: {summary_csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
