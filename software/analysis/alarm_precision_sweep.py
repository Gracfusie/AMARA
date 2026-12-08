#!/usr/bin/env python3
"""Sweep SW/HW precision settings and summarize MSE/TV/JS vs exact inference.

Edit SAMPLE_CASES, INT_BITS_SCAN, and FRAC_BITS_SCAN below to control experiments.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from statistics import mean, stdev
from typing import Any

import numpy as np

CURRENT_DIR = Path(__file__).resolve().parent
SOFTWARE_DIR = CURRENT_DIR.parent
if str(SOFTWARE_DIR) not in sys.path:
    sys.path.insert(0, str(SOFTWARE_DIR))

from analysis.hw_quality_assessment import compare_posteriors


@dataclass
class ExperimentSetting:
    label: str
    sampler_mode: str  # sw or hw
    int_bits: int | None = None
    frac_bits: int | None = None


@dataclass
class SampleCase:
    name: str
    ggir_rel: str
    bif_rel: str


# ===== USER INPUT AREA =====
# 1) Put sample list here.
SAMPLE_CASES = [
    SampleCase(
        name="alarm",
        ggir_rel="compiler/frontend_gen/bn_alarm.ggir",
        bif_rel="app/bn/2_medium_net_alarm.bif",
    ),
]

# 2) Independent scans for int bits and frac bits.
INT_BITS_SCAN = [7, 6, 5, 4, 3, 2]
FRAC_BITS_SCAN = [8, 6, 5, 4, 3, 2]

# 3) Seeds per setting (repeat runs).
SEEDS = [101, 202, 303, 404, 505]
# ===== END USER INPUT AREA =====


def _build_settings() -> list[ExperimentSetting]:
    settings: list[ExperimentSetting] = [ExperimentSetting(label="sw", sampler_mode="sw")]
    for int_bits in INT_BITS_SCAN:
        for frac_bits in FRAC_BITS_SCAN:
            settings.append(
                ExperimentSetting(
                    label=f"hw_i{int_bits}_f{frac_bits}",
                    sampler_mode="hw",
                    int_bits=int_bits,
                    frac_bits=frac_bits,
                )
            )
    return settings


def _build_config(base_seed: int, output_path: Path, setting: ExperimentSetting) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        "iterations": 15000,
        "burnin": 300,
        "thin": 40,
        "temperature": 1.0,
        "backend": {"device": "cpu", "mode": "sequential"},
        "sampler": "gibbs",
        "sampler_mode": setting.sampler_mode,
        "init": "random",
        "seed": base_seed,
        "use_energy": False,
        "max_config": True,
        "hw_shift_bias_enabled": True,
        "verbose": False,
        "output": str(output_path),
        "trajectory_output_dir": "software/out/bn",
        "posterior_analysis": False,
        "report_interval": 0,
    }

    if setting.sampler_mode == "hw":
        g_width = int(setting.int_bits) + int(setting.frac_bits) + 1
        cfg["fix_param"] = {
            "signed": True,
            "int_bits": int(setting.int_bits),
            "frac_bits": int(setting.frac_bits),
        }
        cfg["gumbel_param"] = {"u_width": 8, "entry_count": 64, "g_width": g_width}

    return cfg


def _run_one(
    py_exec: Path,
    software_dir: Path,
    ggir_path: Path,
    bif_path: Path,
    output_dir: Path,
    setting: ExperimentSetting,
    seed: int,
) -> dict[str, float]:
    run_tag = setting.label.replace(".", "_").replace("=", "").replace(",", "_")
    sample_path = output_dir / f"samples_{run_tag}_seed{seed}.npy"
    cfg_path = output_dir / f"cfg_{run_tag}_seed{seed}.json"

    cfg = _build_config(seed, sample_path, setting)
    cfg_path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")

    cmd = [str(py_exec), "main.py", str(ggir_path), str(cfg_path)]
    proc = subprocess.run(cmd, cwd=software_dir, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Run failed for {setting.label}, seed={seed}\n"
            f"STDOUT:\n{proc.stdout[-2000:]}\nSTDERR:\n{proc.stderr[-2000:]}"
        )

    samples = np.load(sample_path)
    assessment = compare_posteriors(samples, str(bif_path))
    if "error" in assessment:
        raise RuntimeError(f"Quality assessment error: {assessment['error']}")

    summary = assessment["summary"]
    return {
        "mse": float(summary["mse"]["mean"]),
        "tv": float(summary["tv_distance"]["mean"]),
        "js": float(summary["js_divergence"]["mean"]),
    }


def _aggregate(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean": float("nan"), "std": float("nan"), "min": float("nan"), "max": float("nan")}
    if len(values) == 1:
        return {"mean": values[0], "std": 0.0, "min": values[0], "max": values[0]}
    return {"mean": mean(values), "std": stdev(values), "min": min(values), "max": max(values)}


def _aggregate_metrics(metric_runs: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    mse_values = [m["mse"] for m in metric_runs]
    tv_values = [m["tv"] for m in metric_runs]
    js_values = [m["js"] for m in metric_runs]
    return {
        "mse": _aggregate(mse_values),
        "tv": _aggregate(tv_values),
        "js": _aggregate(js_values),
    }


def _run_case(repo_root: Path, py_exec: Path, case: SampleCase) -> dict[str, Any]:
    repo_root = Path(__file__).resolve().parents[2]
    software_dir = repo_root / "software"
    ggir_path = repo_root / case.ggir_rel
    bif_path = repo_root / case.bif_rel
    output_dir = software_dir / "out" / "bn" / f"{case.name}_precision_sweep"
    output_dir.mkdir(parents=True, exist_ok=True)
    settings = _build_settings()

    results: list[dict[str, Any]] = []

    for setting in settings:
        metric_runs: list[dict[str, float]] = []
        print(f"\n=== {setting.label} ===")
        for seed in SEEDS:
            metrics = _run_one(py_exec, software_dir, ggir_path, bif_path, output_dir, setting, seed)
            metric_runs.append(metrics)
            print(
                f"  seed={seed}: mean_MSE={metrics['mse']:.6f}, "
                f"mean_TV={metrics['tv']:.6f}, mean_JS={metrics['js']:.6f}"
            )

        agg_metrics = _aggregate_metrics(metric_runs)
        rec: dict[str, Any] = {
            "setting": asdict(setting),
            "seeds": SEEDS,
            "metric_runs": metric_runs,
            "mse_runs": [m["mse"] for m in metric_runs],
            "tv_runs": [m["tv"] for m in metric_runs],
            "js_runs": [m["js"] for m in metric_runs],
            "mse_summary": agg_metrics["mse"],
            "tv_summary": agg_metrics["tv"],
            "js_summary": agg_metrics["js"],
        }
        results.append(rec)
        print(
            f"  -> MSE(avg={agg_metrics['mse']['mean']:.6f}, std={agg_metrics['mse']['std']:.6f})  "
            f"TV(avg={agg_metrics['tv']['mean']:.6f})  "
            f"JS(avg={agg_metrics['js']['mean']:.6f})"
        )

    # Ranking by average MSE
    ranked = sorted(results, key=lambda r: r["mse_summary"]["mean"])

    # Heuristic limit: smallest HW precision whose mean MSE <= 2x SW mean
    sw_mean = next(r["mse_summary"]["mean"] for r in results if r["setting"]["label"] == "sw")
    threshold = 2.0 * sw_mean
    hw_candidates = [
        r
        for r in results
        if r["setting"]["sampler_mode"] == "hw" and r["mse_summary"]["mean"] <= threshold
    ]
    hw_limit = hw_candidates[-1]["setting"]["label"] if hw_candidates else None

    summary = {
        "network": case.name,
        "ggir": str(ggir_path),
        "bif": str(bif_path),
        "seeds": SEEDS,
        "int_bits_scan": INT_BITS_SCAN,
        "frac_bits_scan": FRAC_BITS_SCAN,
        "threshold_rule": "HW mean MSE <= 2x SW mean MSE",
        "sw_mean_mse": sw_mean,
        "threshold": threshold,
        "hw_limit": hw_limit,
        "ranked_by_mean_mse": [
            {
                "label": r["setting"]["label"],
                "sampler_mode": r["setting"]["sampler_mode"],
                "mean_mse": r["mse_summary"]["mean"],
                "std_mse": r["mse_summary"]["std"],
                "mean_tv": r["tv_summary"]["mean"],
                "mean_js": r["js_summary"]["mean"],
            }
            for r in ranked
        ],
        "results": results,
    }

    out_json = output_dir / f"{case.name}_precision_sweep_report.json"
    out_json.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    out_csv = output_dir / f"{case.name}_precision_sweep_summary.csv"
    lines = [
        "label,sampler_mode,int_bits,frac_bits,mean_mse,std_mse,min_mse,max_mse,"
        "mean_tv,std_tv,min_tv,max_tv,mean_js,std_js,min_js,max_js"
    ]
    for r in results:
        s = r["setting"]
        m = r["mse_summary"]
        t = r["tv_summary"]
        j = r["js_summary"]
        lines.append(
            f"{s['label']},{s['sampler_mode']},{s.get('int_bits','')},{s.get('frac_bits','')},"
            f"{m['mean']:.8f},{m['std']:.8f},{m['min']:.8f},{m['max']:.8f},"
            f"{t['mean']:.8f},{t['std']:.8f},{t['min']:.8f},{t['max']:.8f},"
            f"{j['mean']:.8f},{j['std']:.8f},{j['min']:.8f},{j['max']:.8f}"
        )
    out_csv.write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("\n=== SUMMARY (sorted by mean MSE) ===")
    for r in ranked:
        s = r["setting"]
        m = r["mse_summary"]
        t = r["tv_summary"]
        j = r["js_summary"]
        print(
            f"{s['label']:>10}  MSE(mean={m['mean']:.6f},std={m['std']:.6f})  "
            f"TV(mean={t['mean']:.6f})  JS(mean={j['mean']:.6f})"
        )

    print(f"\nSW mean MSE: {sw_mean:.6f}")
    print(f"2x threshold: {threshold:.6f}")
    print(f"Estimated HW limit: {hw_limit}")
    print(f"Saved JSON: {out_json}")
    print(f"Saved CSV : {out_csv}")

    return {
        "case": case.name,
        "sw_mean_mse": sw_mean,
        "threshold": threshold,
        "hw_limit": hw_limit,
        "json": str(out_json),
        "csv": str(out_csv),
    }


def main() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    py_exec = repo_root / "ggvenv" / "bin" / "python"
    global_summary: list[dict[str, Any]] = []

    for case in SAMPLE_CASES:
        print("\n" + "#" * 80)
        print(f"Running case: {case.name}")
        print("#" * 80)
        global_summary.append(_run_case(repo_root, py_exec, case))

    print("\n=== ALL CASES DONE ===")
    for rec in global_summary:
        print(
            f"{rec['case']}: SW_MSE={rec['sw_mean_mse']:.6f}, "
            f"threshold={rec['threshold']:.6f}, HW_limit={rec['hw_limit']}"
        )


if __name__ == "__main__":
    main()
