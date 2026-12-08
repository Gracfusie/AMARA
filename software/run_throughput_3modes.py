#!/usr/bin/env python3
"""Run fair throughput benchmark for 3 backend modes on one GGIR model.

Design goals:
- Measure sweep throughput with minimal interference.
- Do NOT run checkpoint-like work during timed loop:
  no callback, no energy trajectory, no file outputs.
- Report chromatic parallel scale (max variables updated concurrently per color group).
"""

from __future__ import annotations

import argparse
import os
import statistics
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np


@dataclass
class ModeResult:
    mode_tag: str
    requested: str
    active: str
    numba_enabled: bool
    num_colors: int
    max_parallel_vars: int
    sweeps: int
    repeats: int
    throughput_median: float
    throughput_mean: float
    elapsed_median: float
    elapsed_mean: float
    throughputs: list[float]


def _configure_thread_env(threading_layer: str, num_threads: Optional[int]) -> None:
    if threading_layer and threading_layer != "auto":
        os.environ["NUMBA_THREADING_LAYER"] = threading_layer
    if num_threads is not None:
        os.environ["NUMBA_NUM_THREADS"] = str(num_threads)
        os.environ["OMP_NUM_THREADS"] = str(num_threads)


def _effective_numba_runtime(num_threads: Optional[int]) -> tuple[str, Optional[int]]:
    try:
        import numba
    except Exception:
        return "unavailable", None

    if num_threads is not None:
        try:
            numba.set_num_threads(num_threads)
        except Exception:
            pass

    layer = "unknown"
    threads = None
    try:
        # Trigger runtime init for stable query
        threads = int(numba.get_num_threads())
    except Exception:
        threads = None

    try:
        layer = str(numba.threading_layer())
    except Exception:
        layer = "unknown"

    return layer, threads


def _build_sampler(
    model,
    temperature: float,
    backend_device: str,
    backend_mode: str,
    max_config: bool,
):
    from gibbs_sampler import GibbsSampler, ConstantTemperature

    sampler = GibbsSampler(
        model=model,
        temperature=temperature,
        use_energy=True,
        max_config=max_config,
        temperature_schedule=ConstantTemperature(temperature),
        backend_mode=backend_mode,
        backend_device=backend_device,
    )
    return sampler


def _run_mode(
    model,
    mode_tag: str,
    backend_device: str,
    backend_mode: str,
    temperature: float,
    seed: int,
    sweeps: int,
    warmup_sweeps: int,
    repeats: int,
    max_parallel_vars: int,
    max_config: bool,
) -> ModeResult:
    sampler = _build_sampler(model, temperature, backend_device, backend_mode, max_config)
    info = sampler.get_backend_info()

    requested = f"{backend_device}.{backend_mode}"
    active = f"{info['resolved_device']}.{info['mode']}"

    # Warmup (JIT compile etc.) excluded from timing.
    sampler.initialize_random(seed=seed)
    for _ in range(max(0, warmup_sweeps)):
        sampler.step()
        if hasattr(sampler, "_update_mfc_bias_if_needed"):
            sampler._update_mfc_bias_if_needed()

    throughputs: list[float] = []
    elapsed_list: list[float] = []

    for rep in range(repeats):
        sampler.initialize_random(seed=seed + rep)

        start = time.perf_counter()
        for _ in range(sweeps):
            sampler.step()
            if hasattr(sampler, "_update_mfc_bias_if_needed"):
                sampler._update_mfc_bias_if_needed()
        elapsed = time.perf_counter() - start

        elapsed_list.append(elapsed)
        thr = (sweeps / elapsed) if elapsed > 0 else 0.0
        throughputs.append(thr)

    return ModeResult(
        mode_tag=mode_tag,
        requested=requested,
        active=active,
        numba_enabled=bool(info.get("numba_enabled", False)),
        num_colors=int(info.get("num_colors", 0)),
        max_parallel_vars=max_parallel_vars if backend_mode == "chromatic" else 1,
        sweeps=sweeps,
        repeats=repeats,
        throughput_median=float(statistics.median(throughputs)),
        throughput_mean=float(statistics.mean(throughputs)),
        elapsed_median=float(statistics.median(elapsed_list)),
        elapsed_mean=float(statistics.mean(elapsed_list)),
        throughputs=throughputs,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Benchmark throughput for cpu seq / cpu chr / gpu chr on one GGIR model",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("ggir", type=str, help="Path to input GGIR file")
    parser.add_argument("--sweeps", type=int, default=500, help="Timed sweeps per repeat")
    parser.add_argument("--repeats", type=int, default=3, help="Number of timed repeats")
    parser.add_argument("--warmup-sweeps", type=int, default=3, help="Untimed warmup sweeps")
    parser.add_argument("--temperature", type=float, default=2.0, help="Sampling temperature")
    parser.add_argument("--max-config", action="store_true", help="Use exp(+E/T) instead of exp(-E/T)")
    parser.add_argument("--seed", type=int, default=233, help="Random seed base")
    parser.add_argument(
        "--threading-layer",
        type=str,
        default="auto",
        choices=["auto", "omp", "workqueue", "tbb"],
        help="Numba threading layer (applies before importing sampler)",
    )
    parser.add_argument("--num-threads", type=int, default=None, help="Numba/OpenMP thread count")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    ggir_path = Path(args.ggir).resolve()
    if not ggir_path.is_file():
        print(f"[ERROR] GGIR file not found: {ggir_path}")
        return 1

    _configure_thread_env(args.threading_layer, args.num_threads)

    from gibbs_sampler import load_model

    model = load_model(str(ggir_path))
    color_groups = model.get_color_groups()
    max_parallel_vars = max((len(group) for group in color_groups), default=1)
    group_sizes = [len(group) for group in color_groups]

    threading_layer, runtime_threads = _effective_numba_runtime(args.num_threads)

    print("=" * 88)
    print("GGIR Throughput Benchmark (No-checkpoint timed loop)")
    print("=" * 88)
    print(f"Model: {ggir_path}")
    print(f"Variables: {model.num_variables}")
    print(f"Color groups: {len(color_groups)}")
    print(f"Color group sizes: {group_sizes}")
    print(f"Chromatic max parallel vars: {max_parallel_vars}")
    print(f"Sweeps per run: {args.sweeps}, repeats: {args.repeats}, warmup: {args.warmup_sweeps}")
    print(f"Max config (prob uses +E/T): {args.max_config}")
    print(f"Numba threading layer: {threading_layer}")
    print(f"Numba runtime threads: {runtime_threads}")

    mode_specs = [
        # ("cpu_seq", "cpu", "sequential"),
        # ("cpu_chr", "cpu", "chromatic"),
        ("gpu_chr", "gpu", "chromatic"),
    ]

    results: list[ModeResult] = []
    for tag, device, mode in mode_specs:
        result = _run_mode(
            model=model,
            mode_tag=tag,
            backend_device=device,
            backend_mode=mode,
            temperature=args.temperature,
            seed=args.seed,
            sweeps=args.sweeps,
            warmup_sweeps=args.warmup_sweeps,
            repeats=args.repeats,
            max_parallel_vars=max_parallel_vars,
            max_config=args.max_config,
        )
        results.append(result)

    print("\n" + "-" * 88)
    print("RESULTS")
    print("-" * 88)
    print(
        f"{'mode':<10} {'requested':<16} {'active':<16} {'median_sweeps/s':>16} {'mean_sweeps/s':>16} {'chr_parallel':>12}"
    )
    for r in results:
        print(
            f"{r.mode_tag:<10} {r.requested:<16} {r.active:<16} "
            f"{r.throughput_median:>16.2f} {r.throughput_mean:>16.2f} {r.max_parallel_vars:>12d}"
        )

    print("\nPer-run throughputs (sweeps/s):")
    for r in results:
        thr_items = ", ".join(f"{v:.2f}" for v in r.throughputs)
        print(f"  {r.mode_tag}: [{thr_items}]")

    gpu_chr_result = next((r for r in results if r.mode_tag == "gpu_chr"), None)
    if gpu_chr_result is not None and gpu_chr_result.active.startswith("gpu."):
        print("\nNote: gpu_chr is running on GPU backend.")
    else:
        print("\nNote: gpu_chr currently falls back to cpu chromatic in this project.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
