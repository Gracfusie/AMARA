#!/usr/bin/env python3
"""
Main entry point for Gibbs sampling
"""

import argparse
import json
import os
import re
import numpy as np
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

try:
    import numba as _numba
except Exception:
    _numba = None

from gibbs_sampler import load_model, GibbsSampler
from gibbs_sampler.temperature_schedule import create_schedule, ConstantTemperature
from compared_sampler import GlauberSampler
from config import load_config_file, merge_configs, convert_to_namespace
from analysis.tsp_analysis import (
    setup_tsp_analysis,
    print_tsp_analysis,
    get_tsp_state_cost,
    get_christofides_cost,
)
from analysis.color_analysis import (
    setup_color_analysis,
    print_color_analysis,
    get_color_edge_violations,
)
from analysis.mesh_analysis import (
    setup_mesh_analysis,
    export_mesh_state_plot,
)
from analysis.posterior_analysis import (
    analyze_posterior,
    print_posterior_summary,
    load_bif_variable_names,
)
from analysis.hw_quality_assessment import (
    compare_posteriors,
    print_quality_report,
    save_quality_report,
)

def _parse_backend_type_token(token: str) -> tuple[str, str]:
    normalized = token.strip().lower().replace('.', '_').replace('-', '_')
    aliases = {
        'sequential': ('cpu', 'sequential'),
        'chromatic': ('cpu', 'chromatic'),
        'chrmatical': ('cpu', 'chromatic'),
        'cpu_sequential': ('cpu', 'sequential'),
        'cpu_chromatic': ('cpu', 'chromatic'),
        'cpu_chrmatical': ('cpu', 'chromatic'),
        'gpu_sequential': ('gpu', 'sequential'),
        'gpu_chromatic': ('gpu', 'chromatic'),
        'gpu_chrmatical': ('gpu', 'chromatic'),
    }
    if normalized not in aliases:
        raise ValueError(
            f"Invalid backend type/name '{token}'. "
            f"Supported: sequential, chromatic, cpu_sequential, cpu_chromatic, gpu_sequential, gpu_chromatic"
        )
    return aliases[normalized]


def parse_backend_config(backend_cfg) -> dict:
    """Parse backend configuration into {'device': ..., 'mode': ..., 'raw': ...}."""
    default = {'device': 'cpu', 'mode': 'sequential', 'raw': backend_cfg}
    if backend_cfg is None:
        return default

    if isinstance(backend_cfg, str):
        device, mode = _parse_backend_type_token(backend_cfg)
        return {'device': device, 'mode': mode, 'raw': backend_cfg}

    if not isinstance(backend_cfg, dict):
        raise ValueError("backend must be a string or object")

    if 'type' in backend_cfg or 'name' in backend_cfg:
        device, mode = _parse_backend_type_token(backend_cfg.get('type') or backend_cfg.get('name'))
        return {'device': device, 'mode': mode, 'raw': backend_cfg}

    device = backend_cfg.get('device')
    mode = backend_cfg.get('mode')

    if device is not None and mode is not None:
        normalized_mode = str(mode).strip().lower()
        if normalized_mode == 'chrmatical':
            normalized_mode = 'chromatic'
        return {
            'device': str(device).strip().lower(),
            'mode': normalized_mode,
            'raw': backend_cfg,
        }

    selected = backend_cfg.get('selected')
    if isinstance(selected, str):
        device, mode = _parse_backend_type_token(selected)
        return {'device': device, 'mode': mode, 'raw': backend_cfg}

    for candidate_device in ('cpu', 'gpu'):
        sub_cfg = backend_cfg.get(candidate_device)
        if not isinstance(sub_cfg, dict):
            continue
        sub_selected = sub_cfg.get('selected') or sub_cfg.get('type') or sub_cfg.get('name')
        if isinstance(sub_selected, str):
            sub_mode = sub_selected.strip().lower()
            if sub_mode == 'chrmatical':
                sub_mode = 'chromatic'
            if sub_mode in ('sequential', 'chromatic'):
                return {'device': candidate_device, 'mode': sub_mode, 'raw': backend_cfg}
        for sub_mode in ('sequential', 'chromatic'):
            mode_entry = sub_cfg.get(sub_mode)
            if mode_entry is True:
                return {'device': candidate_device, 'mode': sub_mode, 'raw': backend_cfg}
            if isinstance(mode_entry, dict) and mode_entry.get('enabled', False):
                return {'device': candidate_device, 'mode': sub_mode, 'raw': backend_cfg}

    return default


def _resolve_bif_path(repo_root: Path, ggir_input: str, explicit_bif: str | None = None) -> Path | None:
    """Resolve BIF path for BN summary naming (explicit path first, then auto-match by GGIR stem)."""
    if explicit_bif:
        explicit_path = Path(explicit_bif)
        if not explicit_path.is_absolute():
            explicit_path = (repo_root / explicit_path).resolve()
        if explicit_path.is_file():
            return explicit_path

    bn_root = repo_root / 'app' / 'bn'
    if not bn_root.is_dir():
        return None

    ggir_stem = Path(ggir_input).stem.lower()
    tokens = [ggir_stem]
    if ggir_stem.startswith('bn_'):
        tokens.append(ggir_stem[3:])
    if '_' in ggir_stem:
        tokens.append(ggir_stem.split('_')[-1])
    tokens = [t for t in dict.fromkeys(tokens) if t]

    best: tuple[int, Path] | None = None
    for path in bn_root.rglob('*.bif'):
        stem = path.stem.lower()
        score = 0
        if stem in tokens:
            score = 3
        elif any(stem.endswith(f"_{t}") for t in tokens):
            score = 2
        elif any(t in stem for t in tokens):
            score = 1
        if score == 0:
            continue

        candidate = (score, path)
        if best is None:
            best = candidate
            continue

        best_score, best_path = best
        if score > best_score or (score == best_score and len(path.name) < len(best_path.name)):
            best = candidate

    return best[1] if best is not None else None


def _build_parallel_tempering_temperatures(num_chains: int) -> list[float]:
    """Build temperature ladder T_i = i / (N - i), i in [0, N-1], with a safe floor."""
    if num_chains < 2:
        raise ValueError("parallel_chains must be >= 2")

    temps: list[float] = []
    for i in range(num_chains):
        denom = num_chains - i
        if denom <= 0:
            raise ValueError(f"Invalid chain index for ladder: i={i}, N={num_chains}")
        t_i = float(i) / float(denom)
        temps.append(max(t_i, 1e-12))
    return temps


def _build_parallel_swap_pairs(num_chains: int, even_leading: bool) -> list[tuple[int, int]]:
    """Build adjacent swap pairs for even-leading or odd-leading batch exchange."""
    start = 0 if even_leading else 1
    return [(left, left + 1) for left in range(start, num_chains - 1, 2)]


def _stable_sigmoid(x: float) -> float:
    """Numerically stable sigmoid for swap probability."""
    if x >= 0.0:
        z = float(np.exp(-x))
        return 1.0 / (1.0 + z)
    z = float(np.exp(x))
    return z / (1.0 + z)


def _glauber_swap_accept(chain_sampler, log_accept_ratio: float, swap_rng: np.random.Generator) -> bool:
    """Sample Glauber/Barker acceptance; use Gumbel-Max in HW mode for consistency."""
    if str(getattr(chain_sampler, 'sampler_mode', 'sw')).strip().lower() == 'hw':
        # Two-class Gumbel-Max over logits [log_accept_ratio, 0].
        # Reuse sampler/backend HW Gumbel LUT path so swap sampling matches backend behavior.
        if hasattr(chain_sampler, '_create_fx_value') and hasattr(chain_sampler, '_sample_hw_gumbel_fix_backend'):
            delta_fix = int(chain_sampler._create_fx_value(float(log_accept_ratio)))
            accept_score = delta_fix + int(chain_sampler._sample_hw_gumbel_fix_backend())
            reject_score = int(chain_sampler._sample_hw_gumbel_fix_backend())
            return bool(accept_score >= reject_score)

    # SW path: direct Bernoulli(sigmoid(log_accept_ratio)).
    p_swap = _stable_sigmoid(float(log_accept_ratio))
    u = float(swap_rng.random())
    return bool(u < p_swap)


def _load_init_state_spec(init_state_spec, expected_len: int) -> list[int]:
    if init_state_spec is None:
        return []

    if isinstance(init_state_spec, np.ndarray):
        state_values = [int(value) for value in init_state_spec.tolist()]
    elif isinstance(init_state_spec, (list, tuple)):
        state_values = [int(value) for value in init_state_spec]
    elif isinstance(init_state_spec, str):
        spec = init_state_spec.strip()
        if spec.startswith('@'):
            spec = Path(spec[1:]).read_text(encoding='utf-8')
        elif os.path.isfile(spec):
            spec = Path(spec).read_text(encoding='utf-8')

        try:
            parsed = json.loads(spec)
            if isinstance(parsed, list):
                state_values = [int(value) for value in parsed]
            else:
                raise ValueError("JSON init_state must be a list")
        except Exception:
            tokens = [token for token in re.split(r'[\s,]+', spec) if token]
            state_values = [int(token) for token in tokens]
    else:
        raise TypeError(f"Unsupported init_state type: {type(init_state_spec).__name__}")

    if len(state_values) != expected_len:
        raise ValueError(f"init_state length mismatch: expected {expected_len}, got {len(state_values)}")

    return state_values


def _parallel_chain_step(chain_sampler, chain_temp: float, sweep_idx: int, need_energy: bool = False) -> float:
    """Run one sweep for a single temperature chain and optionally return its energy."""
    chain_sampler.temperature = chain_temp
    chain_sampler.current_iteration = sweep_idx
    chain_sampler.step()
    if hasattr(chain_sampler, '_update_mfc_bias_if_needed'):
        chain_sampler._update_mfc_bias_if_needed()
    if not need_energy:
        return float('nan')
    return float(chain_sampler.compute_total_energy())


def run_sampling(args):
    """Run Gibbs sampling with given arguments"""
    
    ############################
    # 1. MODEL
    print(f"Loading model from {args.input}...")
    model = load_model(args.input)
    print(f"Model loaded: {model.num_variables} variables")
    
    # Print model statistics
    local_factor_refs = sum(len(var.factors) for var in model.variables)
    unique_global_factors = len(model.get_global_factors())
    print(f"Total factors (local refs): {local_factor_refs}")
    print(f"Total factors (unique global): {unique_global_factors}")
    dep_graph = model.build_dependency_graph()
    color_dict = model.greedy_coloring()
    num_colors = (max(color_dict.values()) + 1) if color_dict else 0
    print(f"Dependency graph: {dep_graph.number_of_nodes()} nodes, {dep_graph.number_of_edges()} edges")
    print(f"Greedy coloring: {num_colors} colors")
    
    ############################
    # 2. SAMPLER
    sampler_type = str(getattr(args, 'sampler', 'gibbs')).strip().lower()
    glauber_types = {
        'glauber': None,
        'glauber_bit_flip': 'bit_flip',
        'glauber_adjacent': 'adjacent',
        'bit_flip': 'bit_flip',
        'adjacent': 'adjacent',
    }
    is_glauber = sampler_type in glauber_types

    # proposal: explicit arg > sampler_type alias > config 'proposal' field > default
    if is_glauber:
        proposal = (
            glauber_types[sampler_type]
            or str(getattr(args, 'proposal', 'bit_flip')).strip().lower()
        )
    else:
        proposal = 'bit_flip'  # unused for gibbs

    parallel_cfg = getattr(args, 'parallel_tempering', {}) if isinstance(getattr(args, 'parallel_tempering', {}), dict) else {}
    parallel_enabled = bool(parallel_cfg.get('enabled', False))
    parallel_swap_interval = int(parallel_cfg.get('swap_interval', 20))
    parallel_chain_count = int(parallel_cfg.get('parallel_chains', 16))
    parallel_swap_method = str(parallel_cfg.get('swap_method', 'mh')).strip().lower()
    default_workers = max(1, min(parallel_chain_count, os.cpu_count() or parallel_chain_count))
    parallel_chain_workers = int(parallel_cfg.get('chain_workers', default_workers))
    parallel_temperatures = _build_parallel_tempering_temperatures(parallel_chain_count) if parallel_enabled else []
    parallel_samplers = []
    parallel_swap_attempts = 0
    parallel_swap_accepts = 0
    state_batched = None
    use_backend_batched = False

    # Initialize sampler
    if parallel_enabled:
        if is_glauber:
            raise ValueError("temperature.type in {'parallel','parallel-glauber'} only supports Gibbs sampler")
        sampler_tag = 'gibbs_parallel_glauber' if parallel_swap_method == 'glauber' else 'gibbs_parallel'
        sampler_label = 'Gibbs Parallel Tempering (Glauber swap)' if parallel_swap_method == 'glauber' else 'Gibbs Parallel Tempering'
    else:
        sampler_tag = f'glauber_{proposal}' if is_glauber else 'gibbs'
        sampler_label = f'Glauber ({proposal})' if is_glauber else 'Gibbs'

    use_energy = bool(getattr(args, 'use_energy', not args.probability))

    print(f"\nInitializing {sampler_label} sampler...")
    print(f"  Use energy formulation: {use_energy}")
    print(f"  Max config (prob uses +E/T): {bool(args.max_config)}")
    print(f"  Requested backend: {args.backend['device']}.{args.backend['mode']}")
    if parallel_enabled:
        temp_type_str = 'parallel-glauber' if parallel_swap_method == 'glauber' else 'parallel'
        print(f"  Temperature type: {temp_type_str}")
        print(f"  Parallel chains: {parallel_chain_count}")
        print(f"  Swap interval: {parallel_swap_interval}")
        print(f"  Swap method: {parallel_swap_method}")
        print(f"  Chain workers: {parallel_chain_workers}")
        print(f"  Temperature ladder: T_i = i/(N-i), N={parallel_chain_count}")
    else:
        temp_sched = getattr(args, 'temperature_schedule', None)
        if isinstance(temp_sched, ConstantTemperature):
            print(f"  Temperature: {args.temperature}")
        elif temp_sched is not None:
            t0 = float(temp_sched.get_temperature(0))
            t_end_idx = max(int(args.iterations + args.burnin) - 1, 0)
            t_end = float(temp_sched.get_temperature(t_end_idx))
            print(f"  Temperature schedule: {temp_sched.__class__.__name__} (T0={t0}, Tend={t_end})")
            print(f"  Temperature (current): {args.temperature}")
        else:
            print(f"  Temperature: {args.temperature}")
    if not is_glauber:
        print(f"  Sampler mode: {args.sampler_mode}")

    _common_kwargs = dict(
        model=model,
        use_energy=use_energy,
        max_config=bool(args.max_config),
        log_file=args.log_file,
        backend_mode=args.backend['mode'],
        backend_device=args.backend['device'],
        mfc_params=getattr(args, 'mfc', None),
    )

    if parallel_enabled:
        for chain_idx, chain_temp in enumerate(parallel_temperatures):
            chain_sampler = GibbsSampler(
                temperature=chain_temp,
                temperature_schedule=ConstantTemperature(chain_temp),
                sampler_mode=args.sampler_mode,
                hw_shift_bias_enabled=bool(getattr(args, 'hw_shift_bias_enabled', False)),
                float_param=args.float_param,
                fix_param=args.fix_param,
                gumbel_param=args.gumbel_param,
                **_common_kwargs,
            )
            parallel_samplers.append(chain_sampler)

        sampler = parallel_samplers[0]

        # Prefer backend-level chain+variable parallelism when all chains use compatible chromatic numba backends.
        if (
            all(getattr(cs, '_numba_backend', None) is not None for cs in parallel_samplers)
            and all(getattr(cs, 'backend_mode', None) == 'chromatic' for cs in parallel_samplers)
            and all(hasattr(getattr(cs, '_numba_backend', None), 'sweep_batched_chromatic') for cs in parallel_samplers)
        ):
            state_batched = np.stack([cs.state.copy() for cs in parallel_samplers], axis=0).astype(np.int32, copy=False)
            for chain_idx, chain_sampler in enumerate(parallel_samplers):
                chain_sampler.state = state_batched[chain_idx]
            use_backend_batched = True
    else:
        if is_glauber:
            sampler = GlauberSampler(
                proposal=proposal,
                temperature=args.temperature,
                temperature_schedule=getattr(args, 'temperature_schedule', None),
                **_common_kwargs,
            )
        else:
            sampler = GibbsSampler(
                temperature=args.temperature,
                temperature_schedule=getattr(args, 'temperature_schedule', None),
                sampler_mode=args.sampler_mode,
                hw_shift_bias_enabled=bool(getattr(args, 'hw_shift_bias_enabled', False)),
                float_param=args.float_param,
                fix_param=args.fix_param,
                gumbel_param=args.gumbel_param,
                **_common_kwargs,
            )

    backend_info = sampler.get_backend_info()
    print(
        f"  Active backend: {backend_info['resolved_device']}.{backend_info['mode']} "
        f"(numba={backend_info['numba_enabled']})"
    )
    if args.backend['device'] == 'gpu' and backend_info['resolved_device'] != 'gpu':
        print("  Note: GPU backend is not available yet; using CPU numba backend.")
    if args.backend['mode'] != backend_info['mode']:
        print(f"  Note: requested mode {args.backend['mode']} downgraded to {backend_info['mode']}.")
    if backend_info['mode'] == 'chromatic':
        print(f"  Chromatic groups: {backend_info['num_colors']}")
    if backend_info.get('mfc_enabled', False):
        print("  MFC dynamic bias: enabled")

    if not use_energy and parallel_enabled:
        raise ValueError("use_energy=false does not support parallel tempering")
    
    # Initialize state
    explicit_init_state = _load_init_state_spec(getattr(args, 'init_state', None), model.num_variables)
    if parallel_enabled:
        if explicit_init_state:
            for chain_sampler in parallel_samplers:
                chain_sampler.initialize_state(explicit_init_state)
            print("  Initial state: explicit init_state")
        elif args.init == 'random':
            base_seed = int(args.seed)
            for chain_idx, chain_sampler in enumerate(parallel_samplers):
                chain_sampler.initialize_random(seed=base_seed + chain_idx)
            print(f"  Initial state: random (per-chain seed starts from {base_seed})")
        else:
            for chain_sampler in parallel_samplers:
                chain_sampler.initialize_uniform(label=0)
            print(f"  Initial state: uniform (label=0, all chains)")
    else:
        if explicit_init_state:
            sampler.initialize_state(explicit_init_state)
            print("  Initial state: explicit init_state")
        elif args.init == 'random':
            sampler.initialize_random(seed=args.seed)
            print(f"  Initial state: random (seed={args.seed})")
        else:
            sampler.initialize_uniform(label=0)
            print(f"  Initial state: uniform (label=0)")
    
    tsp_cost_mat = setup_tsp_analysis(args.input, model.num_variables)
    color_ctx = setup_color_analysis(args.input, model.num_variables)
    mesh_ctx = setup_mesh_analysis(args.input, model.num_variables)
    has_tsp_analysis = tsp_cost_mat is not None
    has_color_analysis = color_ctx is not None
    has_mesh_analysis = mesh_ctx is not None

    def append_analysis_summary(msg: str, state: np.ndarray) -> str:
        if has_tsp_analysis:
            tsp_cost = get_tsp_state_cost(state, tsp_cost_mat)
            christofides_cost = get_christofides_cost(tsp_cost_mat)
            if tsp_cost is not None:
                msg += f", cost={tsp_cost:.4f}"
            if christofides_cost is not None:
                msg += f", christofides={christofides_cost:.4f}"
        if has_color_analysis:
            color_viol = get_color_edge_violations(state, color_ctx)
            if color_viol is not None:
                msg += f", color_edge_viol={color_viol}"
        return msg

    def print_analysis(state: np.ndarray, indent: str = ""):
        if has_tsp_analysis:
            print_tsp_analysis(state, tsp_cost_mat, indent=indent)
        if has_color_analysis:
            print_color_analysis(state, color_ctx, indent=indent)

    def export_mesh_plot(state: np.ndarray, tag: str, indent: str = ""):
        if not has_mesh_analysis:
            return

        if args.log_file:
            log_base = Path(args.log_file).with_suffix("")
        else:
            out_dir = Path(__file__).resolve().parent / 'out'
            out_dir.mkdir(parents=True, exist_ok=True)
            log_base = out_dir / Path(args.input).stem
        output_path = log_base.parent / f"{Path(args.input).stem}_{tag}.png"
        mode_name = str(mesh_ctx.get('mode', 'mesh')).upper()
        title = f"{Path(args.input).stem} - {mode_name} - {tag}"
        exported = export_mesh_state_plot(state, mesh_ctx, output_path, title=title)
        if exported is not None:
            print(f"{indent}{mode_name}: 2D state plot saved to {exported}")

    # Print initial metric
    initial_energy = None
    initial_state = sampler.get_current_state()
    if use_energy:
        initial_energy = sampler.compute_total_energy()
        msg = f"  Initial energy: {initial_energy:.4f}"
    else:
        msg = "  Initial metric: energy-disabled (use_energy=false)"
    msg = append_analysis_summary(msg, initial_state)
    print(msg)
    print_analysis(initial_state, indent="  ")
    export_mesh_plot(initial_state, tag="initial", indent="  ")

    repo_root = Path(__file__).resolve().parent.parent
    trajectory_dir = Path(getattr(args, 'trajectory_output_dir', repo_root / 'software' / 'out'))
    if not trajectory_dir.is_absolute():
        trajectory_dir = (repo_root / trajectory_dir).resolve()
    trajectory_dir.mkdir(parents=True, exist_ok=True)

    model_tag = Path(args.input).stem
    initial_state_path = trajectory_dir / f"{model_tag}_{sampler_tag}_initial_state.txt"
    np.savetxt(initial_state_path, np.asarray(initial_state, dtype=np.int32), fmt='%d')
    print(f"  Initial state exported to: {initial_state_path}")

    if args.only_init:
        print("\nOnly-init mode: initial state captured, sampling skipped.")
        return np.array([]), sampler
    
    # Setup callback for progress
    def progress_callback(iteration, state, sampler):
        if (iteration + 1) % args.report_interval == 0:
            # export_mesh_plot(state, tag=f"iter_{iteration + 1:06d}", indent="  ")
        # if args.verbose and (iteration + 1) % args.report_interval == 0:
            if use_energy:
                energy = sampler.compute_total_energy()
                print(f"Iteration {iteration + 1}/{args.iterations + args.burnin}: "
                      f"Energy = {energy:.4f}, T = {float(sampler.temperature):.6f}")
            else:
                print(f"Iteration {iteration + 1}/{args.iterations + args.burnin}")
            print_analysis(state, indent="  ")
    
    ############################
    # 3. SAMPLING
    # Run sampling
    adaptive_stop_enabled = bool(getattr(args, 'adaptive_stop_enabled', False))
    edge_viol_ratio = float(getattr(args, 'edge_viol_ratio', 0.01))
    extra_sweeps_after_threshold = int(getattr(args, 'extra_sweeps_after_threshold', 100))
    max_sweeps = int(getattr(args, 'max_sweeps', args.iterations + args.burnin))

    if not use_energy and adaptive_stop_enabled:
        raise ValueError("use_energy=false does not support adaptive stop")

    print(f"\nRunning {sampler_label} sampling...")
    print(f"  Iterations: {args.iterations}")
    print(f"  Burn-in: {args.burnin}")
    print(f"  Thinning: {args.thin}")
    if adaptive_stop_enabled:
        target_edge_viol = max(0, int(np.floor(unique_global_factors * edge_viol_ratio)))
        print("  Adaptive stop: enabled")
        print(f"  Edge-violation target: <= {target_edge_viol} ({edge_viol_ratio * 100:.2f}% of {unique_global_factors})")
        print(f"  Extra sweeps after target: {extra_sweeps_after_threshold}")
        print(f"  Max sweeps: {max_sweeps}")
    
    start_time = time.time()

    if parallel_enabled:
        samples_list = []
        callback_fn = progress_callback if (args.verbose or has_mesh_analysis) else None
        total_sweeps_target = max_sweeps if adaptive_stop_enabled else (args.iterations + args.burnin)
        trigger_sweep_idx = None
        stop_after_sweep_count = None
        target_edge_viol = max(0, int(np.floor(unique_global_factors * edge_viol_ratio)))
        even_leading = True
        swap_rng = np.random.default_rng(int(args.seed) + 7919)
        max_workers = max(1, min(parallel_chain_workers, parallel_chain_count))
        if use_backend_batched:
            print("  Parallel execution path: backend batched chromatic (chain + variable parallel)")
        else:
            print("  Parallel execution path: host-managed multi-chain")
        if backend_info.get('resolved_device') == 'gpu' and max_workers > 1:
            print("  Note: forcing chain_workers=1 for GPU backend to avoid multi-threaded launch contention.")
            max_workers = 1

        prev_numba_threads = None
        if (
            backend_info.get('resolved_device') == 'cpu'
            and backend_info.get('mode') == 'chromatic'
            and max_workers > 1
            and _numba is not None
        ):
            try:
                prev_numba_threads = int(_numba.get_num_threads())
                if prev_numba_threads > 1:
                    _numba.set_num_threads(1)
                    print(
                        "  Note: set numba threads per chain to 1 in parallel tempering "
                        f"(previous={prev_numba_threads}) to reduce nested parallel oversubscription."
                    )
            except Exception:
                prev_numba_threads = None

        try:
            with ThreadPoolExecutor(max_workers=max_workers) as executor:
                for sweep_idx in range(total_sweeps_target):
                    do_swap = (parallel_swap_interval > 0 and (sweep_idx + 1) % parallel_swap_interval == 0)

                    if use_backend_batched:
                        primary_backend = parallel_samplers[0]._numba_backend
                        if sampler.sampler_mode == 'hw':
                            max_labels = int(primary_backend._structures['max_labels'])
                            random_u_hw_batched = np.empty(
                                (parallel_chain_count, model.num_variables, max_labels),
                                dtype=np.int32,
                            )
                            for chain_idx, chain_sampler in enumerate(parallel_samplers):
                                random_u_hw_batched[chain_idx, :, :] = chain_sampler._rng.integers(
                                    1,
                                    1 << int(primary_backend._gumbel_u_width),
                                    size=(model.num_variables, max_labels),
                                    dtype=np.int32,
                                )
                            random_u_batched = None
                        else:
                            random_u_batched = np.empty((parallel_chain_count, model.num_variables), dtype=np.float64)
                            for chain_idx, chain_sampler in enumerate(parallel_samplers):
                                random_u_batched[chain_idx, :] = chain_sampler._rng.random(model.num_variables, dtype=np.float64)
                            random_u_hw_batched = None

                        primary_backend.sweep_batched_chromatic(
                            state_batched,
                            np.asarray(parallel_temperatures, dtype=np.float64),
                            random_u_batched=random_u_batched,
                            random_u_hw_batched=random_u_hw_batched,
                        )
                        chain_energies = [float('nan')] * parallel_chain_count
                        chain_energies[0] = float(parallel_samplers[0].compute_total_energy())
                        if do_swap:
                            for chain_idx in range(1, parallel_chain_count):
                                chain_energies[chain_idx] = float(parallel_samplers[chain_idx].compute_total_energy())
                    else:
                        if max_workers <= 1:
                            chain_energies = [float('nan')] * parallel_chain_count
                            for chain_idx, (chain_sampler, chain_temp) in enumerate(zip(parallel_samplers, parallel_temperatures)):
                                need_energy = do_swap or (chain_idx == 0)
                                chain_energies[chain_idx] = _parallel_chain_step(
                                    chain_sampler,
                                    chain_temp,
                                    sweep_idx,
                                    need_energy=need_energy,
                                )
                        else:
                            futures = []
                            for chain_idx, (chain_sampler, chain_temp) in enumerate(zip(parallel_samplers, parallel_temperatures)):
                                need_energy = do_swap or (chain_idx == 0)
                                futures.append(
                                    executor.submit(
                                        _parallel_chain_step,
                                        chain_sampler,
                                        chain_temp,
                                        sweep_idx,
                                        need_energy,
                                    )
                                )
                            chain_energies = [future.result() for future in futures]

                    if do_swap:
                        swap_pairs = _build_parallel_swap_pairs(parallel_chain_count, even_leading=even_leading)
                        even_leading = not even_leading
                        for left_idx, right_idx in swap_pairs:
                            left_sampler = parallel_samplers[left_idx]
                            right_sampler = parallel_samplers[right_idx]
                            e_left = chain_energies[left_idx]
                            e_right = chain_energies[right_idx]

                            sign_left = -1.0 if left_sampler.max_config else 1.0
                            sign_right = -1.0 if right_sampler.max_config else 1.0
                            beta_left = sign_left / max(parallel_temperatures[left_idx], 1e-12)
                            beta_right = sign_right / max(parallel_temperatures[right_idx], 1e-12)

                            log_accept_ratio = (beta_left - beta_right) * (e_left - e_right)
                            parallel_swap_attempts += 1
                            if parallel_swap_method == 'glauber':
                                accept = _glauber_swap_accept(left_sampler, log_accept_ratio, swap_rng)
                            else:
                                if log_accept_ratio >= 0.0:
                                    accept = True
                                else:
                                    u = float(swap_rng.random())
                                    accept = bool(np.log(max(u, 1e-300)) < log_accept_ratio)

                            if accept:
                                tmp_state = left_sampler.state.copy()
                                left_sampler.state[:] = right_sampler.state
                                right_sampler.state[:] = tmp_state
                                chain_energies[left_idx], chain_energies[right_idx] = e_right, e_left
                                parallel_swap_accepts += 1

                    primary_energy = float(chain_energies[0])
                    if hasattr(sampler, 'sweep_energy_trajectory'):
                        sampler.sweep_energy_trajectory.append(primary_energy)

                    if sweep_idx >= args.burnin and (sweep_idx - args.burnin) % args.thin == 0:
                        samples_list.append(sampler.state.copy())
                        if hasattr(sampler, 'energy_trajectory'):
                            sampler.energy_trajectory.append(primary_energy)

                    if adaptive_stop_enabled:
                        edge_viol = int(round(primary_energy + unique_global_factors))
                        if trigger_sweep_idx is None and edge_viol <= target_edge_viol:
                            trigger_sweep_idx = sweep_idx
                            stop_after_sweep_count = min(total_sweeps_target, sweep_idx + 1 + extra_sweeps_after_threshold)
                            print(
                                f"  Target reached at sweep {sweep_idx + 1}: "
                                f"edge_viol={edge_viol}, energy={primary_energy:.4f}; "
                                f"will stop at sweep {stop_after_sweep_count}."
                            )

                    if callback_fn is not None:
                        callback_fn(sweep_idx, sampler.state, sampler)

                    if stop_after_sweep_count is not None and (sweep_idx + 1) >= stop_after_sweep_count:
                        break
        finally:
            if prev_numba_threads is not None and _numba is not None:
                try:
                    _numba.set_num_threads(prev_numba_threads)
                except Exception:
                    pass

        actual_sweeps = sweep_idx + 1 if total_sweeps_target > 0 else 0
        samples = np.array(samples_list)
        if adaptive_stop_enabled:
            args.iterations = max(actual_sweeps - args.burnin, 0)
        if parallel_swap_attempts > 0:
            swap_accept_rate = parallel_swap_accepts / parallel_swap_attempts
            print(
                f"  Parallel swaps: attempts={parallel_swap_attempts}, "
                f"accepted={parallel_swap_accepts}, accept_rate={swap_accept_rate:.4f}"
            )
    elif adaptive_stop_enabled:
        samples_list = []
        callback_fn = progress_callback if (args.verbose or has_mesh_analysis) else None

        trigger_sweep_idx = None
        stop_after_sweep_count = None
        target_edge_viol = max(0, int(np.floor(unique_global_factors * edge_viol_ratio)))

        for sweep_idx in range(max_sweeps):
            sampler.temperature = sampler.temperature_schedule.get_temperature(sweep_idx)
            sampler.current_iteration = sweep_idx
            sampler.step()

            if hasattr(sampler, '_update_mfc_bias_if_needed'):
                sampler._update_mfc_bias_if_needed()

            current_energy = float(sampler.compute_total_energy())
            if hasattr(sampler, 'sweep_energy_trajectory'):
                sampler.sweep_energy_trajectory.append(current_energy)

            if sweep_idx >= args.burnin and (sweep_idx - args.burnin) % args.thin == 0:
                samples_list.append(sampler.state.copy())
                if hasattr(sampler, 'energy_trajectory'):
                    sampler.energy_trajectory.append(current_energy)

            edge_viol = int(round(current_energy + unique_global_factors))
            if trigger_sweep_idx is None and edge_viol <= target_edge_viol:
                trigger_sweep_idx = sweep_idx
                stop_after_sweep_count = min(max_sweeps, sweep_idx + 1 + extra_sweeps_after_threshold)
                print(
                    f"  Target reached at sweep {sweep_idx + 1}: "
                    f"edge_viol={edge_viol}, energy={current_energy:.4f}; "
                    f"will stop at sweep {stop_after_sweep_count}."
                )

            if callback_fn is not None:
                callback_fn(sweep_idx, sampler.state, sampler)

            if stop_after_sweep_count is not None and (sweep_idx + 1) >= stop_after_sweep_count:
                break

        actual_sweeps = sweep_idx + 1 if max_sweeps > 0 else 0
        samples = np.array(samples_list)
        args.iterations = max(actual_sweeps - args.burnin, 0)
    else:
        samples = sampler.run(
            num_iterations=args.iterations,
            burn_in=args.burnin,
            thin=args.thin,
            callback=progress_callback if (args.verbose or has_mesh_analysis) else None
        )
    
    elapsed_time = time.time() - start_time
    total_sweeps = len(getattr(sampler, 'sweep_energy_trajectory', []))
    if total_sweeps == 0:
        total_sweeps = args.iterations + args.burnin
    sweep_throughput = (total_sweeps / elapsed_time) if elapsed_time > 0 else 0.0
    sample_throughput = (len(samples) / elapsed_time) if elapsed_time > 0 else 0.0
    
    print(f"\nSampling completed in {elapsed_time:.2f} seconds")
    print(f"Absolute time: {elapsed_time:.4f} s")
    print(f"Throughput: {sweep_throughput:.2f} sweeps/s, {sample_throughput:.2f} samples/s")
    print(f"Collected {len(samples)} samples")
    
    # Final statistics
    final_energy = None
    final_state = sampler.get_current_state()
    if use_energy:
        final_energy = sampler.compute_total_energy()
        print(f"Final energy: {final_energy:.4f}")
        print(f"Energy change: {final_energy - initial_energy:.4f}")
    else:
        print("Final energy: skipped (use_energy=false)")
    print_analysis(final_state)
    export_mesh_plot(final_state, tag="final")

    # Save trajectories (full sweep trajectory + thin-sample trajectory)
    repo_root = Path(__file__).resolve().parent.parent
    trajectory_dir = Path(getattr(args, 'trajectory_output_dir', repo_root / 'software' / 'out'))
    if not trajectory_dir.is_absolute():
        trajectory_dir = (repo_root / trajectory_dir).resolve()
    trajectory_dir.mkdir(parents=True, exist_ok=True)

    model_tag = Path(args.input).stem
    sweep_traj = np.array(getattr(sampler, 'sweep_energy_trajectory', []), dtype=np.float64)
    thin_traj = np.array(getattr(sampler, 'energy_trajectory', []), dtype=np.float64)
    sweep_traj_path = trajectory_dir / f"{model_tag}_{sampler_tag}_trajectory.npy"
    thin_traj_path = trajectory_dir / f"{model_tag}_{sampler_tag}_trajectory_thin.npy"
    sweep_traj_csv_path = trajectory_dir / f"{model_tag}_{sampler_tag}_trajectory.csv"
    thin_traj_csv_path = trajectory_dir / f"{model_tag}_{sampler_tag}_trajectory_thin.csv"
    np.save(sweep_traj_path, sweep_traj)
    np.save(thin_traj_path, thin_traj)
    sweep_traj_csv = np.column_stack((np.arange(len(sweep_traj), dtype=np.int64), sweep_traj))
    thin_traj_csv = np.column_stack((np.arange(len(thin_traj), dtype=np.int64), thin_traj))
    np.savetxt(
        sweep_traj_csv_path,
        sweep_traj_csv,
        delimiter=',',
        header='sweep_index,energy',
        comments='',
        fmt=['%d', '%.10f'],
    )
    np.savetxt(
        thin_traj_csv_path,
        thin_traj_csv,
        delimiter=',',
        header='sample_index,energy',
        comments='',
        fmt=['%d', '%.10f'],
    )
    print(f"Saved trajectory (per sweep): {sweep_traj_path}")
    print(f"Saved trajectory (thin samples): {thin_traj_path}")
    print(f"Saved trajectory CSV (per sweep): {sweep_traj_csv_path}")
    print(f"Saved trajectory CSV (thin samples): {thin_traj_csv_path}")
    
    # Save samples if requested
    if args.output:
        print(f"\nSaving samples to {args.output}...")
        np.save(args.output, samples)
        print(f"Samples saved (shape: {samples.shape})")
    
    # Posterior analysis
    enable_posterior_analysis = getattr(args, 'posterior_analysis', False) or getattr(args, 'enable_posterior_analysis', False)
    if enable_posterior_analysis and len(samples) > 0:
        energy_trajectory = thin_traj if len(thin_traj) > 0 else None
        posterior_output_dir = trajectory_dir / f"{model_tag}_{sampler_tag}_posterior"
        posterior_stats = analyze_posterior(samples, posterior_output_dir, energy_trajectory, prefix=model_tag)
        explicit_bif = getattr(args, 'bif_path', None) or getattr(args, 'bif', None)
        bif_path = _resolve_bif_path(repo_root, args.input, explicit_bif)
        variable_names = None
        if bif_path is not None:
            variable_names = load_bif_variable_names(bif_path, expected_num_variables=model.num_variables)
            if variable_names is None:
                print(f"[WARN] BIF variable names mismatch/unavailable from: {bif_path}")
            else:
                print(f"[INFO] using BIF variable names from: {bif_path}")
        else:
            print("[INFO] BIF file not found; posterior summary will use variable indices")

        print_posterior_summary(posterior_stats, variable_names=variable_names)
        
        # HW quality assessment if using HW mode
        sampler_mode = getattr(args, 'sampler_mode', 'sw')
        if str(sampler_mode).strip().lower() == 'hw' and bif_path is not None:
            print("\n" + "="*60)
            print("HARDWARE QUALITY ASSESSMENT")
            print("="*60)
            try:
                quality_assessment = compare_posteriors(samples, str(bif_path), variable_names)
                print_quality_report(quality_assessment)
                
                # Save quality report
                quality_report_path = posterior_output_dir / f"{model_tag}_hw_quality_report.json"
                save_quality_report(quality_assessment, str(quality_report_path))
            except Exception as e:
                print(f"[WARN] HW quality assessment failed: {e}")
    
    # Compute and display statistics
    # if args.stats:
    #     print("\n" + "="*60)
    #     print("SAMPLING STATISTICS")
    #     print("="*60)
        
    #     # Per-variable label distribution
    #     print("\nLabel distributions (first 10 variables):")
    #     for i in range(min(10, model.num_variables)):
    #         var = model.get_variable(i)
    #         label_counts = np.bincount(samples[:, i], minlength=var.num_labels)
    #         label_probs = label_counts / len(samples)
    #         print(f"  VP({i}): {label_probs}")
        
    #     # Average energy over samples
    #     print(f"\nAverage final energy: {final_energy:.4f}")
        
    #     # Acceptance statistics (all labels should be accepted in Gibbs)
    #     print(f"Total samples collected: {len(samples)}")
    
    return samples, sampler

def parse():
    parser = argparse.ArgumentParser(
        description='Gibbs Sampler for Graphical Models',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )

    # Two positional arguments: input and config
    parser.add_argument('input', type=str,
                        help='Input .ggir file')
    parser.add_argument('config', type=str,
                        help='Path to JSON config file')
    parser.add_argument('--only-init', action='store_true', default=False,
                        help='Print initial state/energy and exit before sampling')
    parser.add_argument('--init-state', '--init_state', dest='init_state', type=str, default=None,
                        help='Explicit initial state (JSON list, comma-separated list, or @path/file path)')
    parser.add_argument('--init-state-file', '--init_state_file', dest='init_state_file', type=str, default=None,
                        help='File containing explicit initial state (JSON list or comma-separated list)')

    parsed = parser.parse_args()

    # Load config file (required)
    try:
        config_dict = load_config_file(parsed.config)
        print(f"Loaded config from: {parsed.config}")
    except FileNotFoundError as e:
        print(f"Error: {e}")
        exit(1)
    except Exception as e:
        print(f"Error reading config file: {e}")
        exit(1)

    # Convert config dict to namespace and set the input positional
    args = convert_to_namespace(config_dict)
    args.input = parsed.input
    args.only_init = bool(parsed.only_init or getattr(args, 'only_init', False))
    if parsed.init_state is not None:
        args.init_state = parsed.init_state
    if parsed.init_state_file is not None:
        args.init_state_file = parsed.init_state_file

    if getattr(args, 'init_state_file', None):
        args.init_state = f"@{args.init_state_file}"

    # Build temperature schedule from config if provided.
    # Support two shapes:
    # - 'temperature' can be a dict: { 'type': 'linear', 'initial_temp': ..., ... }
    # - or 'temperature_schedule' can be provided similarly.
    temp_schedule_cfg = None
    if hasattr(args, 'temperature') and isinstance(args.temperature, dict):
        temp_schedule_cfg = args.temperature
    elif hasattr(args, 'temperature_schedule') and isinstance(args.temperature_schedule, dict):
        temp_schedule_cfg = args.temperature_schedule

    args.parallel_tempering = {
        'enabled': False,
        'swap_interval': 20,
        'parallel_chains': 16,
        'chain_workers': 1,
        'swap_method': 'mh',
    }
    if temp_schedule_cfg is not None:
        # Extract schedule type/name
        schedule_type = str(temp_schedule_cfg.get('type') or temp_schedule_cfg.get('name') or 'constant').strip().lower()
        params = {k: v for k, v in temp_schedule_cfg.items() if k not in ('type', 'name')}

        if schedule_type in ('parallel', 'parallel-glauber'):
            try:
                swap_interval = int(params.get('swap_interval', 20))
                parallel_chains = int(params.get('parallel_chains', 16))
                default_workers = max(1, min(parallel_chains, os.cpu_count() or parallel_chains))
                chain_workers = int(params.get('chain_workers', default_workers))
            except Exception:
                print("Error: parallel temperature params swap_interval/parallel_chains/chain_workers must be integers")
                exit(1)
            swap_method = str(params.get('swap_method', 'mh')).strip().lower()
            if schedule_type == 'parallel-glauber':
                swap_method = 'glauber'
            if swap_interval <= 0:
                print("Error: parallel temperature swap_interval must be > 0")
                exit(1)
            if parallel_chains < 2:
                print("Error: parallel temperature parallel_chains must be >= 2")
                exit(1)
            if chain_workers <= 0:
                print("Error: parallel temperature chain_workers must be > 0")
                exit(1)
            if swap_method not in ('mh', 'glauber'):
                print("Error: parallel temperature swap_method must be one of {'mh', 'glauber'}")
                exit(1)

            args.parallel_tempering = {
                'enabled': True,
                'swap_interval': swap_interval,
                'parallel_chains': parallel_chains,
                'chain_workers': chain_workers,
                'swap_method': swap_method,
            }
            # Parallel tempering owns per-chain temperatures; keep a safe scalar default.
            args.temperature = 1.0
            args.temperature_schedule = ConstantTemperature(args.temperature)
        else:
            try:
                schedule = create_schedule(schedule_type, **params)
            except Exception as e:
                print(f"Error creating temperature schedule: {e}")
                exit(1)

            args.temperature_schedule = schedule
            # Ensure args.temperature has a numeric value.
            # For schedule-style config (e.g. temperature as dict), use the
            # schedule's first-step temperature instead of falling back to 1.0.
            if not (hasattr(args, 'temperature') and isinstance(getattr(args, 'temperature'), (int, float))):
                try:
                    args.temperature = float(schedule.get_temperature(0))
                except Exception:
                    args.temperature = float(params.get('initial_temp', params.get('temperature', 1.0)))
    else:
        # No schedule provided: use constant temperature value if present, else default
        if not hasattr(args, 'temperature') or not isinstance(args.temperature, (int, float)):
            args.temperature = 1.0
        args.temperature_schedule = ConstantTemperature(args.temperature)

    try:
        args.backend = parse_backend_config(getattr(args, 'backend', None))
    except Exception as e:
        print(f"Error parsing backend configuration: {e}")
        exit(1)

    if bool(getattr(args, 'parallel_tempering', {}).get('enabled', False)):
        if args.backend.get('mode') != 'chromatic':
            print("Error: temperature.type in {'parallel', 'parallel-glauber'} requires backend mode 'chromatic' (or alias 'chrmatical')")
            exit(1)

    # Optional MFC hyperparameters from dedicated config file.
    # Preferred shape: "mfc_config": "./configs/mfc_hyperparams.json"
    # Fallback shape: inline object "mfc": {"alpha": ..., "lambda": ..., "f": ...}
    args.mfc = None
    mfc_cfg = None
    mfc_cfg_path = getattr(args, 'mfc_config', None)
    if mfc_cfg_path:
        try:
            mfc_cfg = load_config_file(mfc_cfg_path)
        except Exception as e:
            print(f"Error reading MFC config file: {e}")
            exit(1)
    elif hasattr(args, 'mfc') and isinstance(args.mfc, dict):
        mfc_cfg = args.mfc

    if isinstance(mfc_cfg, dict):
        missing = [key for key in ('alpha', 'lambda', 'f') if key not in mfc_cfg]
        if missing:
            print(f"Error: MFC config missing fields: {', '.join(missing)}")
            exit(1)
        try:
            args.mfc = {
                'alpha': float(mfc_cfg['alpha']),
                'lambda': float(mfc_cfg['lambda']),
                'f': int(mfc_cfg['f']),
            }
        except Exception as e:
            print(f"Error parsing MFC hyperparameters: {e}")
            exit(1)

    # Apply sensible defaults if not specified in config
    if not hasattr(args, 'iterations') or args.iterations is None:
        args.iterations = 1000
    if not hasattr(args, 'burnin') or args.burnin is None:
        args.burnin = 100
    if not hasattr(args, 'thin') or args.thin is None:
        args.thin = 1
    if not hasattr(args, 'temperature') or args.temperature is None:
        args.temperature = 1.0
    if not hasattr(args, 'init') or args.init is None:
        args.init = 'random'
    if not hasattr(args, 'seed') or args.seed is None:
        args.seed = 42
    if not hasattr(args, 'report_interval') or args.report_interval is None:
        args.report_interval = 100
    if not hasattr(args, 'backend') or args.backend is None:
        args.backend = {'device': 'cpu', 'mode': 'sequential', 'raw': None}

    if not hasattr(args, 'sampler_mode') or args.sampler_mode is None:
        args.sampler_mode = 'sw'
    args.sampler_mode = str(args.sampler_mode).strip().lower()
    if args.sampler_mode not in ('sw', 'hw'):
        print("Error: sampler_mode must be 'sw' or 'hw'")
        exit(1)

    if not hasattr(args, 'float_param') or args.float_param is None:
        args.float_param = {'dtype': 'float64'}
    if not isinstance(args.float_param, dict):
        print("Error: float_param must be an object with field 'dtype'")
        exit(1)
    float_dtype = str(args.float_param.get('dtype', 'float64')).strip().lower()
    if float_dtype not in ('float16', 'float32', 'float64'):
        print("Error: float_param.dtype must be one of float16, float32, float64")
        exit(1)
    args.float_param = {'dtype': float_dtype}

    if not hasattr(args, 'fix_param') or args.fix_param is None:
        args.fix_param = {'signed': True, 'int_bits': 3, 'frac_bits': 8}
    if not isinstance(args.fix_param, dict):
        print("Error: fix_param must be an object with fields signed/int_bits/frac_bits")
        exit(1)
    try:
        fix_signed = bool(args.fix_param.get('signed', True))
        fix_int_bits = int(args.fix_param.get('int_bits', 3))
        fix_frac_bits = int(args.fix_param.get('frac_bits', 8))
    except Exception:
        print("Error: fix_param fields must be numeric/bool")
        exit(1)
    if fix_int_bits < 0 or fix_frac_bits < 0:
        print("Error: fix_param.int_bits and fix_param.frac_bits must be >= 0")
        exit(1)
    args.fix_param = {
        'signed': fix_signed,
        'int_bits': fix_int_bits,
        'frac_bits': fix_frac_bits,
    }

    if not hasattr(args, 'gumbel_param') or args.gumbel_param is None:
        args.gumbel_param = {}
    if not isinstance(args.gumbel_param, dict):
        print("Error: gumbel_param must be an object")
        exit(1)
    try:
        u_width = int(args.gumbel_param.get('u_width', 8))
    except Exception:
        print("Error: gumbel_param.u_width must be integer")
        exit(1)
    if u_width < 3:
        print("Error: gumbel_param.u_width must be >= 3")
        exit(1)
    derived_entry_count = 1 << (u_width - 2)
    requested_entry_count = args.gumbel_param.get('entry_count', None)
    if requested_entry_count is not None and int(requested_entry_count) != derived_entry_count:
        print(f"Error: gumbel_param.entry_count must equal 1<<(u_width-2)={derived_entry_count}")
        exit(1)

    default_g_width = (1 if fix_signed else 0) + fix_int_bits + fix_frac_bits
    try:
        g_width = int(args.gumbel_param.get('g_width', default_g_width))
    except Exception:
        print("Error: gumbel_param.g_width must be integer")
        exit(1)
    if g_width != default_g_width:
        print(f"Error: gumbel_param.g_width ({g_width}) must equal fix width ({default_g_width})")
        exit(1)
    args.gumbel_param = {
        'u_width': u_width,
        'entry_count': derived_entry_count,
        'g_width': g_width,
    }

    # Sampler type and Glauber proposal
    if not hasattr(args, 'sampler') or args.sampler is None:
        args.sampler = 'gibbs'
    if not hasattr(args, 'proposal') or args.proposal is None:
        args.proposal = 'bit_flip'

    # Boolean flags default to False when missing
    if not hasattr(args, 'probability'):
        args.probability = False
    if hasattr(args, 'use_energy'):
        args.use_energy = bool(args.use_energy)
        args.probability = not args.use_energy
    else:
        args.use_energy = not bool(args.probability)
    if not hasattr(args, 'max_config'):
        # Auto-set max_config for probability-mode HW sampling:
        # Log-domain values require max-comparison to select highest probability.
        if not args.use_energy and hasattr(args, 'sampler_mode') and str(args.sampler_mode).strip().lower() == 'hw':
            args.max_config = True
            print("[INFO] Auto-set max_config=True for use_energy=false + sampler_mode=hw (log-domain max-comparison)")
        else:
            args.max_config = False
    args.max_config = bool(args.max_config)
    if not hasattr(args, 'hw_shift_bias_enabled'):
        args.hw_shift_bias_enabled = False
    args.hw_shift_bias_enabled = bool(args.hw_shift_bias_enabled)
    if not hasattr(args, 'verbose'):
        args.verbose = False
    if not hasattr(args, 'stats'):
        args.stats = False

    # Optional outputs
    if not hasattr(args, 'output'):
        args.output = None
    if not hasattr(args, 'log_file'):
        args.log_file = None
        # Override log_file: always generate from input GGIR basename + timestamp
        from datetime import datetime
        out_dir = Path(__file__).resolve().parent / 'out'
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now().strftime('%Y%m%d_%H%M%S')
        model_base = Path(args.input).stem if args.input else 'model'
        # args.log_file = str(out_dir / f"{model_base}_{ts}.log")
    return args


def main():
    
    args = parse()
    
    try:
        samples, sampler = run_sampling(args)
    except Exception as e:
        print(f"\nError: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    return 0


if __name__ == '__main__':
    exit(main())
