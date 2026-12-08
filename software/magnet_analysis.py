#!/usr/bin/env python3
"""Collect magnetization arrays from RTL assignment snapshots.

This script scans sample folders such as ``mesh_n16_l2_s00_t60`` under
``sim/result``, reads each snapshot's ``rtl_assignment.json``, computes the
magnetization, and groups the results into an array per sample directory.

Magnetization definition:

* 2-label case (Ising / q=2 Potts):
  ``m = (N(label=1) - N(label=0)) / N = 2 * mean(label) - 1``
* q-label Potts (q>2):
  ``m = (q * max_k p_k - 1) / (q - 1)`` where ``p_k`` is the fraction of label
  ``k``. This yields ``m in [0, 1]``.
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt


SAMPLE_RE = re.compile(r"^(?P<prefix>.+)_s(?P<sample>\d+)_t(?P<temp>[^/]+)$")
SWEEP_RE = re.compile(r"^sweep_(\d+)$")
LABEL_RE = re.compile(r"(?:^|_)l(\d+)(?:$|_)")


@dataclass(frozen=True)
class SnapshotResult:
    name: str
    sweep_index: int | None
    assignment_path: Path
    num_variables: int
    num_labels: int
    magnetization: float


@dataclass(frozen=True)
class SampleResult:
    sample_dir: Path
    sample_name: str
    sample_index: int | None
    temperature: str | None
    temperature_value: float | None
    snapshots: list[SnapshotResult]


@dataclass(frozen=True)
class SampleTStats:
    sample_name: str
    sample_index: int | None
    temperature_int: int
    selected_sweep_indices: list[int | None]
    selected_snapshot_names: list[str]
    selected_magnetization: list[float]
    mean_magnetization: float
    var_magnetization: float


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _default_result_root() -> Path:
    return _repo_root() / "sim" / "result"


def _default_output_dir() -> Path:
    return _repo_root() / "software" / "out" / "magnet"


def _parse_temp_token(token: str | None) -> float | None:
    if token is None:
        return None
    normalized = token.replace("p", ".")
    try:
        return float(normalized)
    except ValueError:
        return None


def _sample_sort_key(path: Path) -> tuple[str, int, float, str]:
    match = SAMPLE_RE.match(path.name)
    if match is None:
        return (path.name, -1, float("inf"), path.name)

    sample_index = int(match.group("sample"))
    temp_token = match.group("temp")
    temp_value = _parse_temp_token(temp_token)
    return (
        match.group("prefix"),
        sample_index,
        temp_value if temp_value is not None else float("inf"),
        temp_token,
    )


def _sweep_sort_key(path: Path) -> tuple[int, str]:
    match = SWEEP_RE.match(path.name)
    if match is None:
        return (10**18, path.name)
    return (int(match.group(1)), path.name)


def _discover_sample_dirs(result_root: Path, pattern: str) -> list[Path]:
    sample_dirs = [path for path in result_root.glob(pattern) if path.is_dir()]
    sample_dirs.sort(key=_sample_sort_key)
    return sample_dirs


def _collect_samples_for_pattern(result_root: Path, pattern: str) -> tuple[list[SampleResult], list[str]]:
    sample_dirs = _discover_sample_dirs(result_root, pattern)
    if not sample_dirs:
        raise FileNotFoundError(
            f"No sample directories matched pattern '{pattern}' under {result_root}"
        )

    samples: list[SampleResult] = []
    skipped: list[str] = []
    for sample_dir in sample_dirs:
        try:
            result = _collect_one_sample(sample_dir)
        except ValueError as exc:
            skipped.append(f"{sample_dir.name}: {exc}")
            continue
        if result is not None:
            samples.append(result)

    return samples, skipped


def _discover_assignment_files(sample_dir: Path) -> list[tuple[str, int | None, Path]]:
    sweep_dirs = [path for path in sample_dir.iterdir() if path.is_dir() and SWEEP_RE.match(path.name)]
    sweep_dirs.sort(key=_sweep_sort_key)

    assignments: list[tuple[str, int | None, Path]] = []
    if sweep_dirs:
        for sweep_dir in sweep_dirs:
            assignment_path = sweep_dir / "rtl_assignment.json"
            if not assignment_path.is_file():
                continue
            sweep_match = SWEEP_RE.match(sweep_dir.name)
            sweep_index = int(sweep_match.group(1)) if sweep_match is not None else None
            assignments.append((sweep_dir.name, sweep_index, assignment_path))
        return assignments

    assignment_path = sample_dir / "rtl_assignment.json"
    if assignment_path.is_file():
        assignments.append((sample_dir.name, None, assignment_path))
    return assignments


def _load_assignment_values(path: Path) -> list[int]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)

    if not isinstance(payload, dict):
        raise ValueError(f"Assignment JSON must be an object: {path}")

    try:
        ordered_keys = sorted(payload.keys(), key=lambda key: int(key))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Assignment keys must be integer-like strings: {path}") from exc

    values: list[int] = []
    for key in ordered_keys:
        value = payload[key]
        if not isinstance(value, int):
            raise ValueError(f"Assignment value must be int at {path}:{key}")
        values.append(value)

    if not values:
        raise ValueError(f"Empty assignment JSON: {path}")
    if any(value < 0 for value in values):
        raise ValueError(f"Unresolved negative labels found in assignment: {path}")
    return values


def _infer_num_labels(sample_dir: Path, values: Iterable[int]) -> int:
    label_match = LABEL_RE.search(sample_dir.name)
    if label_match is not None:
        return int(label_match.group(1))

    max_value = max(values)
    return max_value + 1


def _compute_magnetization(values: list[int], num_labels: int) -> float:
    total = len(values)
    if total == 0:
        raise ValueError("Cannot compute magnetization from an empty state")
    if num_labels <= 1:
        return 0.0

    if num_labels == 2:
        spin_sum = sum(2 * value - 1 for value in values)
        return spin_sum / total

    counts = Counter(values)
    dominant_count = max(counts.values())
    dominant_ratio = dominant_count / total
    return (num_labels * dominant_ratio - 1.0) / (num_labels - 1.0)


def _is_int_temperature(value: float | None) -> bool:
    if value is None:
        return False
    return abs(value - round(value)) < 1e-9


def _compute_sample_t_stats(sample: SampleResult) -> SampleTStats | None:
    if not _is_int_temperature(sample.temperature_value):
        return None

    temperature_int = int(round(sample.temperature_value))
    if temperature_int < 0 or temperature_int > 63:
        return None

    ordered = sorted(
        sample.snapshots,
        key=lambda item: (item.sweep_index if item.sweep_index is not None else 10**18, item.name),
    )

    if len(ordered) < 3:
        return None

    selected = ordered[2:]
    if not selected:
        return None

    mags = [item.magnetization for item in selected]
    mean_mag = sum(mags) / len(mags)
    var_mag = sum((value - mean_mag) ** 2 for value in mags) / len(mags)

    return SampleTStats(
        sample_name=sample.sample_name,
        sample_index=sample.sample_index,
        temperature_int=temperature_int,
        selected_sweep_indices=[item.sweep_index for item in selected],
        selected_snapshot_names=[item.name for item in selected],
        selected_magnetization=mags,
        mean_magnetization=mean_mag,
        var_magnetization=var_mag,
    )


def _build_tcoeff_lists(samples: list[SampleResult]) -> tuple[list[float | None], list[float | None], list[SampleTStats]]:
    per_t_means: dict[int, list[float]] = {t: [] for t in range(64)}
    per_t_vars: dict[int, list[float]] = {t: [] for t in range(64)}
    sample_stats: list[SampleTStats] = []

    for sample in samples:
        stat = _compute_sample_t_stats(sample)
        if stat is None:
            continue
        sample_stats.append(stat)
        per_t_means[stat.temperature_int].append(stat.mean_magnetization)
        per_t_vars[stat.temperature_int].append(stat.var_magnetization)

    mag_tcoeff: list[float | None] = []
    suscept_tcoeff: list[float | None] = []
    for t in range(64):
        means = per_t_means[t]
        variances = per_t_vars[t]
        mag_tcoeff.append(sum(means) / len(means) if means else None)
        suscept_tcoeff.append(sum(variances) / len(variances) if variances else None)

    return mag_tcoeff, suscept_tcoeff, sample_stats


def _tcoeff_to_T(tcoeff: float) -> float | None:
    denom = 64.0 - tcoeff
    if abs(denom) < 1e-12:
        return None
    return tcoeff / denom


def _series_in_T_space(t_values: list[int], values: list[float | None]) -> tuple[list[float], list[float]]:
    x_vals: list[float] = []
    y_vals: list[float] = []
    for tcoeff, value in zip(t_values, values):
        if value is None:
            continue
        t_real = _tcoeff_to_T(float(tcoeff))
        if t_real is None:
            continue
        x_vals.append(t_real)
        y_vals.append(float(value))
    return x_vals, y_vals


def _to_plot_series(values: list[float | None]) -> list[float]:
    return [float("nan") if value is None else float(value) for value in values]


def _extract_xy(x_values: list[float], y_values: list[float | None]) -> tuple[list[float], list[float]]:
    x_out: list[float] = []
    y_out: list[float] = []
    for x, y in zip(x_values, y_values):
        if y is None:
            continue
        y_float = float(y)
        if np.isnan(y_float):
            continue
        x_out.append(float(x))
        y_out.append(y_float)
    return x_out, y_out


def _merge_duplicate_x(x_vals: list[float], y_vals: list[float]) -> tuple[np.ndarray, np.ndarray]:
    if not x_vals:
        return np.array([], dtype=float), np.array([], dtype=float)

    x_arr = np.asarray(x_vals, dtype=float)
    y_arr = np.asarray(y_vals, dtype=float)
    order = np.argsort(x_arr)
    x_sorted = x_arr[order]
    y_sorted = y_arr[order]

    unique_x, inverse = np.unique(x_sorted, return_inverse=True)
    if unique_x.size == x_sorted.size:
        return x_sorted, y_sorted

    y_acc = np.zeros(unique_x.size, dtype=float)
    cnt_acc = np.zeros(unique_x.size, dtype=float)
    for idx, inv in enumerate(inverse):
        y_acc[inv] += y_sorted[idx]
        cnt_acc[inv] += 1.0
    y_mean = y_acc / np.maximum(cnt_acc, 1.0)
    return unique_x, y_mean


def _smooth_xy(
    x_vals: list[float],
    y_vals: list[float],
    *,
    log_x: bool,
    dense_points: int = 400,
    window: int = 7,
) -> tuple[list[float], list[float]]:
    x_arr, y_arr = _merge_duplicate_x(x_vals, y_vals)
    if x_arr.size <= 2:
        return x_arr.tolist(), y_arr.tolist()

    win = min(window, int(x_arr.size))
    if win % 2 == 0:
        win -= 1
    if win >= 3:
        pad = win // 2
        kernel = np.ones(win, dtype=float) / float(win)
        y_pad = np.pad(y_arr, (pad, pad), mode="edge")
        y_smooth = np.convolve(y_pad, kernel, mode="valid")
    else:
        y_smooth = y_arr

    n_points = max(dense_points, int(x_arr.size))
    if log_x:
        pos_mask = x_arr > 0.0
        x_pos = x_arr[pos_mask]
        y_pos = y_smooth[pos_mask]
        if x_pos.size <= 1:
            return x_pos.tolist(), y_pos.tolist()
        x_dense = np.logspace(np.log10(float(np.min(x_pos))), np.log10(float(np.max(x_pos))), num=n_points)
        y_dense = np.interp(x_dense, x_pos, y_pos)
        return x_dense.tolist(), y_dense.tolist()

    x_dense = np.linspace(float(np.min(x_arr)), float(np.max(x_arr)), num=n_points)
    y_dense = np.interp(x_dense, x_arr, y_smooth)
    return x_dense.tolist(), y_dense.tolist()


def _scale_suscept_values(
    case_entries: list[dict],
    mode: str,
) -> dict[str, list[float | None]]:
    raw: dict[str, list[float | None]] = {
        case["case"]: list(case["suscept_tcoeff"]) for case in case_entries
    }
    if mode == "raw":
        return raw

    peaks: dict[str, float] = {}
    for case_name, series in raw.items():
        finite = [abs(float(v)) for v in series if v is not None]
        peaks[case_name] = max(finite) if finite else 0.0

    if mode == "normalize_max":
        scaled: dict[str, list[float | None]] = {}
        for case_name, series in raw.items():
            peak = peaks.get(case_name, 0.0)
            if peak <= 0.0:
                scaled[case_name] = list(series)
            else:
                scaled[case_name] = [None if v is None else float(v) / peak for v in series]
        return scaled

    if mode == "match_l2_peak":
        l2_peaks = [peaks[name] for name in peaks if "_l2" in name and peaks[name] > 0.0]
        if not l2_peaks:
            return raw
        target_peak = float(sum(l2_peaks) / len(l2_peaks))
        scaled = {}
        for case_name, series in raw.items():
            peak = peaks.get(case_name, 0.0)
            if peak <= 0.0:
                scaled[case_name] = list(series)
            else:
                factor = target_peak / peak
                scaled[case_name] = [None if v is None else float(v) * factor for v in series]
        return scaled

    raise ValueError(f"Unsupported susceptibility scale mode: {mode}")


def _plot_tcoeff(
    t_values: list[int],
    mag_tcoeff: list[float | None],
    suscept_tcoeff: list[float | None],
    output_dir: Path,
) -> tuple[Path, Path, Path, Path, Path]:
    mag_path = output_dir / "mag_tcoeff.png"
    suscept_path = output_dir / "suscept_tcoeff.png"
    combined_path = output_dir / "tcoeff.png"
    mag_T_path = output_dir / "mag_T.png"
    suscept_T_path = output_dir / "suscept_T.png"

    mag_series = _to_plot_series(mag_tcoeff)
    suscept_series = _to_plot_series(suscept_tcoeff)
    t_for_mag, mag_in_T = _series_in_T_space(t_values, mag_tcoeff)
    t_for_suscept, suscept_in_T = _series_in_T_space(t_values, suscept_tcoeff)

    mag_points_log = [(x, y) for x, y in zip(t_for_mag, mag_in_T) if x > 0.0]
    suscept_points_log = [(x, y) for x, y in zip(t_for_suscept, suscept_in_T) if x > 0.0]
    t_for_mag_log = [x for x, _ in mag_points_log]
    mag_in_T_log = [y for _, y in mag_points_log]
    t_for_suscept_log = [x for x, _ in suscept_points_log]
    suscept_in_T_log = [y for _, y in suscept_points_log]

    fig1, ax1 = plt.subplots(figsize=(9, 4.5))
    try:
        ax1.plot(t_values, mag_series, marker="o", markersize=3)
        ax1.set_title("mag_tcoeff vs temperature")
        ax1.set_xlabel("temperature_c")
        ax1.set_ylabel("mag_tcoeff")
        ax1.set_xticks(list(range(0, 64, 4)))
        ax1.grid(True, alpha=0.3)
        fig1.tight_layout()
        fig1.savefig(mag_path, dpi=160)
    finally:
        plt.close(fig1)

    fig2, ax2 = plt.subplots(figsize=(9, 4.5))
    try:
        ax2.plot(t_values, suscept_series, marker="o", markersize=3, color="tab:orange")
        ax2.set_title("suscept_tcoeff vs temperature")
        ax2.set_xlabel("temperature_c")
        ax2.set_ylabel("suscept_tcoeff")
        ax2.set_xticks(list(range(0, 64, 4)))
        ax2.grid(True, alpha=0.3)
        fig2.tight_layout()
        fig2.savefig(suscept_path, dpi=160)
    finally:
        plt.close(fig2)

    fig3, (ax31, ax32) = plt.subplots(2, 1, figsize=(9, 8), sharex=True)
    try:
        ax31.plot(t_values, mag_series, marker="o", markersize=3)
        ax31.set_ylabel("mag_tcoeff")
        ax31.set_title("mag_tcoeff / suscept_tcoeff vs temperature")
        ax31.grid(True, alpha=0.3)

        ax32.plot(t_values, suscept_series, marker="o", markersize=3, color="tab:orange")
        ax32.set_xlabel("temperature_c")
        ax32.set_ylabel("suscept_tcoeff")
        ax32.set_xticks(list(range(0, 64, 4)))
        ax32.grid(True, alpha=0.3)

        fig3.tight_layout()
        fig3.savefig(combined_path, dpi=160)
    finally:
        plt.close(fig3)

    fig4, ax4 = plt.subplots(figsize=(9, 4.5))
    try:
        ax4.plot(t_for_mag_log, mag_in_T_log, marker="o", markersize=3)
        ax4.set_xscale("log")
        ax4.set_title("mag_T vs T")
        ax4.set_xlabel("T = tcoeff / (64 - tcoeff)")
        ax4.set_ylabel("mag_T")
        ax4.grid(True, alpha=0.3)
        fig4.tight_layout()
        fig4.savefig(mag_T_path, dpi=160)
    finally:
        plt.close(fig4)

    fig5, ax5 = plt.subplots(figsize=(9, 4.5))
    try:
        ax5.plot(t_for_suscept_log, suscept_in_T_log, marker="o", markersize=3, color="tab:orange")
        ax5.set_xscale("log")
        ax5.set_xlim(left=0.1, right=10)
        ax5.set_title("suscept_T vs T")
        ax5.set_xlabel("T = tcoeff / (64 - tcoeff)")
        ax5.set_ylabel("suscept_T")
        ax5.grid(True, alpha=0.3)
        fig5.tight_layout()
        fig5.savefig(suscept_T_path, dpi=160)
    finally:
        plt.close(fig5)

    return mag_path, suscept_path, combined_path, mag_T_path, suscept_T_path


def _plot_multi_case(
    case_entries: list[dict],
    output_dir: Path,
    suscept_scale_mode: str,
) -> tuple[Path, Path, Path, Path]:
    mag_coeff_path = output_dir / "cases_mag_coeff.png"
    suscept_coeff_path = output_dir / "cases_suscept_coeff.png"
    mag_Tlog_path = output_dir / "cases_mag_T_log.png"
    suscept_Tlog_path = output_dir / "cases_suscept_T_log.png"
    suscept_scaled = _scale_suscept_values(case_entries, suscept_scale_mode)

    fig1, ax1 = plt.subplots(figsize=(10, 6))
    try:
        for case in case_entries:
            t_values = case["t_values"]
            x_raw, y_raw = _extract_xy([float(t) for t in t_values], case["mag_tcoeff"])
            x_smooth, y_smooth = _smooth_xy(x_raw, y_raw, log_x=False)
            ax1.plot(x_smooth, y_smooth, linewidth=2.0, label=case["case"])

        ax1.set_title("mag_coeff (6 cases)")
        ax1.set_xlabel("tcoeff")
        ax1.set_ylabel("mag_coeff")
        ax1.set_xticks(list(range(0, 64, 8)))
        ax1.grid(True, alpha=0.3)
        ax1.legend(loc="best", fontsize=8)
        fig1.tight_layout()
        fig1.savefig(mag_coeff_path, dpi=160)
    finally:
        plt.close(fig1)

    fig2, ax2 = plt.subplots(figsize=(10, 6))
    try:
        for case in case_entries:
            t_values = case["t_values"]
            case_name = case["case"]
            suscept_series = suscept_scaled.get(case_name, case["suscept_tcoeff"])
            x_raw, y_raw = _extract_xy([float(t) for t in t_values], suscept_series)
            x_smooth, y_smooth = _smooth_xy(x_raw, y_raw, log_x=False)
            ax2.plot(x_smooth, y_smooth, linewidth=2.0, label=case_name)

        ax2.set_title("suscept_coeff (6 cases)")
        ax2.set_xlabel("tcoeff")
        ax2.set_ylabel(f"suscept_coeff ({suscept_scale_mode})")
        ax2.set_xticks(list(range(0, 64, 8)))
        ax2.grid(True, alpha=0.3)
        ax2.legend(loc="best", fontsize=8)
        fig2.tight_layout()
        fig2.savefig(suscept_coeff_path, dpi=160)
    finally:
        plt.close(fig2)

    fig3, ax3 = plt.subplots(figsize=(10, 6))
    try:
        for case in case_entries:
            t_values = case["t_values"]
            x_mag, y_mag = _series_in_T_space(t_values, case["mag_tcoeff"])
            x_mag_pos = [x for x in x_mag if x > 0.0]
            y_mag_pos = [y for x, y in zip(x_mag, y_mag) if x > 0.0]
            x_smooth, y_smooth = _smooth_xy(x_mag_pos, y_mag_pos, log_x=True)
            ax3.plot(x_smooth, y_smooth, linewidth=2.0, label=case["case"])

        ax3.set_xscale("log")
        ax3.set_title("mag_T (6 cases)")
        ax3.set_xlabel("T = tcoeff / (64 - tcoeff)")
        ax3.set_ylabel("mag_T")
        ax3.grid(True, alpha=0.3)
        ax3.legend(loc="best", fontsize=8)
        fig3.tight_layout()
        fig3.savefig(mag_Tlog_path, dpi=160)
    finally:
        plt.close(fig3)

    fig4, ax4 = plt.subplots(figsize=(10, 6))
    try:
        for case in case_entries:
            t_values = case["t_values"]
            case_name = case["case"]
            suscept_series = suscept_scaled.get(case_name, case["suscept_tcoeff"])
            x_sus, y_sus = _series_in_T_space(t_values, suscept_series)
            x_sus_pos = [x for x in x_sus if x > 0.0]
            y_sus_pos = [y for x, y in zip(x_sus, y_sus) if x > 0.0]
            x_smooth, y_smooth = _smooth_xy(x_sus_pos, y_sus_pos, log_x=True)
            ax4.plot(x_smooth, y_smooth, linewidth=2.0, label=case_name)

        ax4.set_xscale("log")
        ax4.set_xlim(0.1, 10)
        ax4.set_title("suscept_T (6 cases)")
        ax4.set_xlabel("T = tcoeff / (64 - tcoeff)")
        ax4.set_ylabel(f"suscept_T ({suscept_scale_mode})")
        ax4.grid(True, alpha=0.3)
        ax4.legend(loc="best", fontsize=8)
        fig4.tight_layout()
        fig4.savefig(suscept_Tlog_path, dpi=160)
    finally:
        plt.close(fig4)

    return mag_coeff_path, suscept_coeff_path, mag_Tlog_path, suscept_Tlog_path


def _collect_one_sample(sample_dir: Path) -> SampleResult | None:
    assignments = _discover_assignment_files(sample_dir)
    if not assignments:
        return None

    match = SAMPLE_RE.match(sample_dir.name)
    sample_index = int(match.group("sample")) if match is not None else None
    temperature = match.group("temp") if match is not None else None
    temperature_value = _parse_temp_token(temperature)

    snapshots: list[SnapshotResult] = []
    for snapshot_name, sweep_index, assignment_path in assignments:
        values = _load_assignment_values(assignment_path)
        num_labels = _infer_num_labels(sample_dir, values)
        magnetization = _compute_magnetization(values, num_labels)
        snapshots.append(
            SnapshotResult(
                name=snapshot_name,
                sweep_index=sweep_index,
                assignment_path=assignment_path,
                num_variables=len(values),
                num_labels=num_labels,
                magnetization=magnetization,
            )
        )

    return SampleResult(
        sample_dir=sample_dir,
        sample_name=sample_dir.name,
        sample_index=sample_index,
        temperature=temperature,
        temperature_value=temperature_value,
        snapshots=snapshots,
    )


def _serialize_result(
    result_root: Path,
    pattern: str,
    samples: list[SampleResult],
    sample_stats: list[SampleTStats],
    mag_tcoeff: list[float | None],
    suscept_tcoeff: list[float | None],
    plot_paths: tuple[Path, Path, Path, Path, Path],
) -> dict:
    t_values = list(range(64))
    T_values = [_tcoeff_to_T(float(t)) for t in t_values]
    mag_plot, suscept_plot, combined_plot, mag_T_plot, suscept_T_plot = plot_paths
    return {
        "result_root": str(result_root),
        "pattern": pattern,
        "temperature_range": [0, 63],
        "tcoeff_to_T": "T = tcoeff / (64 - tcoeff)",
        "sweep_selection": "from_3rd_sweep_onward_inclusive",
        "sample_count": len(samples),
        "snapshot_count": sum(len(sample.snapshots) for sample in samples),
        "t_values": t_values,
        "T_values": T_values,
        "mag_tcoeff": mag_tcoeff,
        "suscept_tcoeff": suscept_tcoeff,
        "plot_files": {
            "mag_tcoeff": str(mag_plot),
            "suscept_tcoeff": str(suscept_plot),
            "combined": str(combined_plot),
            "mag_T": str(mag_T_plot),
            "suscept_T": str(suscept_T_plot),
        },
        "tcoeff_sample_stats": [
            {
                "sample": stat.sample_name,
                "sample_index": stat.sample_index,
                "temperature_c": stat.temperature_int,
                "selected_sweep_indices": stat.selected_sweep_indices,
                "selected_snapshot_names": stat.selected_snapshot_names,
                "selected_magnetization": stat.selected_magnetization,
                "mean": stat.mean_magnetization,
                "variance": stat.var_magnetization,
            }
            for stat in sample_stats
        ],
        "samples": [
            {
                "sample": sample.sample_name,
                "sample_index": sample.sample_index,
                "temperature": sample.temperature,
                "temperature_value": sample.temperature_value,
                "num_snapshots": len(sample.snapshots),
                "snapshot_names": [snapshot.name for snapshot in sample.snapshots],
                "sweep_indices": [snapshot.sweep_index for snapshot in sample.snapshots],
                "magnetization": [snapshot.magnetization for snapshot in sample.snapshots],
                "num_variables": [snapshot.num_variables for snapshot in sample.snapshots],
                "num_labels": [snapshot.num_labels for snapshot in sample.snapshots],
            }
            for sample in samples
        ],
    }


def _serialize_multi_case_result(
    result_root: Path,
    case_entries: list[dict],
    plot_paths: tuple[Path, Path, Path, Path],
    suscept_scale_mode: str,
    excluded_cases: list[str],
) -> dict:
    mag_coeff_plot, suscept_coeff_plot, mag_Tlog_plot, suscept_Tlog_plot = plot_paths
    return {
        "result_root": str(result_root),
        "temperature_range": [0, 63],
        "tcoeff_to_T": "T = tcoeff / (64 - tcoeff)",
        "sweep_selection": "from_3rd_sweep_onward_inclusive",
        "suscept_scale_mode": suscept_scale_mode,
        "excluded_cases": excluded_cases,
        "case_count": len(case_entries),
        "plot_files": {
            "cases_mag_coeff": str(mag_coeff_plot),
            "cases_suscept_coeff": str(suscept_coeff_plot),
            "cases_mag_T_log": str(mag_Tlog_plot),
            "cases_suscept_T_log": str(suscept_Tlog_plot),
        },
        "cases": case_entries,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Collect magnetization arrays from sim/result rtl_assignment.json snapshots"
    )
    parser.add_argument(
        "--result-root",
        type=Path,
        default=_default_result_root(),
        help="Directory containing simulation result folders (default: %(default)s)",
    )
    parser.add_argument(
        "--pattern",
        default="mesh_n16_l2_s*_t*",
        help="Glob pattern used under result-root to select sample folders",
    )
    parser.add_argument(
        "--cases",
        default="",
        help=(
            "Comma-separated case prefixes (e.g. mesh_n8_l2,mesh_n8_l3,...). "
            "When set, outputs 6-in-1 combined plots for coeff and T-log."
        ),
    )
    parser.add_argument(
        "--include-l3",
        action="store_true",
        help="Include l=3 cases in multi-case mode (default: excluded)",
    )
    parser.add_argument(
        "--suscept-scale",
        choices=["raw", "normalize_max", "match_l2_peak"],
        default="match_l2_peak",
        help=(
            "Display scaling mode for susceptibility in multi-case figures. "
            "match_l2_peak makes l=4 magnitude visually comparable to l=2."
        ),
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=_default_output_dir(),
        help="Output directory (collect.json and plots are written here)",
    )
    parser.add_argument(
        "--indent",
        type=int,
        default=2,
        help="JSON indent for stdout / output file",
    )
    args = parser.parse_args()

    result_root = args.result_root.resolve()
    if not result_root.is_dir():
        raise FileNotFoundError(f"Result root not found: {result_root}")

    output_dir = args.output.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    cases_arg = args.cases.strip()
    if cases_arg:
        raw_case_prefixes = [item.strip() for item in cases_arg.split(",") if item.strip()]
        if not raw_case_prefixes:
            raise ValueError("--cases is provided but no valid case prefix was parsed")

        case_prefixes: list[str] = []
        excluded_cases: list[str] = []
        for case_prefix in raw_case_prefixes:
            if (not args.include_l3) and re.search(r"_l3(?:$|_)", case_prefix):
                excluded_cases.append(case_prefix)
                continue
            case_prefixes.append(case_prefix)

        if not case_prefixes:
            raise ValueError("All requested cases were filtered out (possibly by default l=3 exclusion)")

        case_entries: list[dict] = []
        for case_prefix in case_prefixes:
            pattern = case_prefix if any(ch in case_prefix for ch in "*?[]") else f"{case_prefix}_s*_t*"
            samples, skipped = _collect_samples_for_pattern(result_root, pattern)
            mag_tcoeff, suscept_tcoeff, sample_stats = _build_tcoeff_lists(samples)
            t_values = list(range(64))
            T_values = [_tcoeff_to_T(float(t)) for t in t_values]

            case_entries.append(
                {
                    "case": case_prefix,
                    "pattern": pattern,
                    "sample_count": len(samples),
                    "snapshot_count": sum(len(sample.snapshots) for sample in samples),
                    "used_sample_stats_count": len(sample_stats),
                    "t_values": t_values,
                    "T_values": T_values,
                    "mag_tcoeff": mag_tcoeff,
                    "suscept_tcoeff": suscept_tcoeff,
                    "skipped": skipped,
                }
            )

        plot_paths = _plot_multi_case(case_entries, output_dir, args.suscept_scale)
        payload = _serialize_multi_case_result(
            result_root,
            case_entries,
            plot_paths,
            args.suscept_scale,
            excluded_cases,
        )

        rendered = json.dumps(payload, ensure_ascii=False, indent=args.indent)
        output_path = output_dir / "collect_cases.json"
        with output_path.open("w", encoding="utf-8") as stream:
            stream.write(rendered)
            stream.write("\n")
    else:
        samples, skipped = _collect_samples_for_pattern(result_root, args.pattern)

        t_values = list(range(64))
        mag_tcoeff, suscept_tcoeff, sample_stats = _build_tcoeff_lists(samples)
        plot_paths = _plot_tcoeff(t_values, mag_tcoeff, suscept_tcoeff, output_dir)

        payload = _serialize_result(
            result_root,
            args.pattern,
            samples,
            sample_stats,
            mag_tcoeff,
            suscept_tcoeff,
            plot_paths,
        )
        if skipped:
            payload["skipped"] = skipped

        rendered = json.dumps(payload, ensure_ascii=False, indent=args.indent)
        output_path = output_dir / "collect.json"
        with output_path.open("w", encoding="utf-8") as stream:
            stream.write(rendered)
            stream.write("\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())