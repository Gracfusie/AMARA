#!/usr/bin/env python3
"""Analyze RTL dumped label memories with GGIR + label_init mapping."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

from gibbs_sampler import load_model, GibbsSampler
from analysis.color_analysis import setup_color_analysis, print_color_analysis
from analysis.mesh_analysis import setup_mesh_analysis, export_mesh_state_plot
from analysis.maxcut_analysis import setup_maxcut_analysis, print_maxcut_analysis


def _strip_known_suffixes(stem: str) -> str:
    if stem.lower().endswith('_p_mfc'):
        stem = stem[:-6]
    if stem.lower().endswith('_mfc'):
        stem = stem[:-4]
    if stem.lower().endswith('_ising'):
        stem = stem[:-6]
    elif stem.lower().endswith('_qubo'):
        stem = stem[:-5]
    elif stem.lower().endswith('_potts'):
        stem = stem[:-6]
    return stem


def _infer_app_type_from_ggir_name(ggir_path: Path) -> str:
    stem = _strip_known_suffixes(ggir_path.stem)
    stem_lower = stem.lower()
    if stem_lower.startswith('maxcut') or re.match(r'^maxg\d+', stem_lower):
        return 'maxcut'
    if '_' not in stem_lower:
        return stem_lower
    return stem_lower.split('_', 1)[0]


def _infer_result_base_from_ggir_name(ggir_path: Path) -> str:
    return _strip_known_suffixes(ggir_path.stem)


@dataclass(frozen=True)
class LabelInitVar:
    var_id: int
    num_labels: int
    block_id: int
    local_vid: int
    is_global: bool
    global_vid: int
    phase_field: int = 0
    dtt_target: int = 0
    is_global_field: int = 0
    state_field: int = 0


@dataclass(frozen=True)
class LabelInitSpec:
    llmem_sub_mem_num: int
    glmem_sub_mem_num: int
    variable_num: int
    vars: List[LabelInitVar]
    new_lmem_enable: bool
    replicas: List[Tuple[int, int, int]]


@dataclass(frozen=True)
class HexSnapshot:
    name: str
    source_dir: Path
    glmem: Dict[int, List[int]]
    llmem: Dict[Tuple[int, int], List[int]]


class _TeeStream:
    def __init__(self, *streams):
        self._streams = streams

    def write(self, data: str) -> int:
        for stream in self._streams:
            stream.write(data)
        return len(data)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()


def _parse_hex_file(path: Path) -> List[int]:
    values: List[int] = []
    with path.open("r", encoding="utf-8") as stream:
        for raw in stream:
            line = raw.split("//", 1)[0].split("#", 1)[0].strip()
            if not line:
                continue
            for token in line.split():
                token = token.strip()
                if not token:
                    continue
                token = token[2:] if token.lower().startswith("0x") else token
                values.append(int(token, 16))
    return values


def _load_label_init(path: Path) -> LabelInitSpec:
    parsed: Dict[str, int] = {}
    vars_list: List[LabelInitVar] = []
    replicas = []

    with path.open("r", encoding="utf-8") as stream:
        for line_no, raw in enumerate(stream, start=1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue

            tokens = line.split()
            if tokens[0] == "VAR":
                if len(tokens) not in (7, 11):
                    raise ValueError(f"Invalid VAR line in {path}:{line_no}: {line}")
                phase_field = int(tokens[7]) if len(tokens) == 11 else 0
                dtt_target = int(tokens[8]) if len(tokens) == 11 else 0
                is_global_field = int(tokens[9]) if len(tokens) == 11 else int(tokens[5])
                state_field = int(tokens[10]) if len(tokens) == 11 else 0
                vars_list.append(
                    LabelInitVar(
                        var_id=int(tokens[1]),
                        num_labels=int(tokens[2]),
                        block_id=int(tokens[3]),
                        local_vid=int(tokens[4]),
                        is_global=int(tokens[5]) != 0,
                        global_vid=int(tokens[6]),
                        phase_field=phase_field,
                        dtt_target=dtt_target,
                        is_global_field=is_global_field,
                        state_field=state_field,
                    )
                )
            elif tokens[0] == "CACHE" and len(tokens) == 5:
                # Replica allocation records follow the owner VAR rows.
                block, address, variable, _phase = map(int, tokens[1:])
                replicas.append((block, address, variable))
            elif len(tokens) == 2:
                parsed[tokens[0]] = int(tokens[1])
            else:
                raise ValueError(f"Invalid line in {path}:{line_no}: {line}")

    required = ("LLMEM_SUB_MEM_NUM", "GLMEM_SUB_MEM_NUM", "VARIABLE_NUM")
    for key in required:
        if key not in parsed:
            raise ValueError(f"Missing key '{key}' in {path}")

    vars_list.sort(key=lambda item: item.var_id)
    if len(vars_list) != parsed["VARIABLE_NUM"]:
        raise ValueError(
            f"VAR count mismatch in {path}: expected {parsed['VARIABLE_NUM']}, got {len(vars_list)}"
        )

    return LabelInitSpec(
        llmem_sub_mem_num=parsed["LLMEM_SUB_MEM_NUM"],
        glmem_sub_mem_num=parsed["GLMEM_SUB_MEM_NUM"],
        variable_num=parsed["VARIABLE_NUM"],
        vars=vars_list,
        replicas=replicas,
        new_lmem_enable=(parsed.get("NEW_LMEM_ENABLE", 0) == 1),
    )


def _decode_submem_address(addr: int, sub_mem_num: int) -> Tuple[int, int]:
    if sub_mem_num <= 0:
        raise ValueError(f"Invalid SUB_MEM_NUM: {sub_mem_num}")
    if addr < 0:
        raise ValueError(f"Address must be non-negative: {addr}")

    if (sub_mem_num & (sub_mem_num - 1)) == 0:
        sel_bits = sub_mem_num.bit_length() - 1
        submem = addr & (sub_mem_num - 1)
        subaddr = addr >> sel_bits
    else:
        submem = addr % sub_mem_num
        subaddr = addr // sub_mem_num
    return submem, subaddr


def _load_snapshot_dir(path: Path, name: str) -> HexSnapshot:
    glmem: Dict[int, List[int]] = {}
    llmem: Dict[Tuple[int, int], List[int]] = {}

    glmem_pat = re.compile(r"^glmem_submem(\d+)\.hex$")
    llmem_pat = re.compile(r"^llmem_block(\d+)_submem(\d+)\.hex$")

    for file in sorted(path.iterdir()):
        if not file.is_file():
            continue

        gl_match = glmem_pat.match(file.name)
        if gl_match is not None:
            submem = int(gl_match.group(1))
            glmem[submem] = _parse_hex_file(file)
            continue

        ll_match = llmem_pat.match(file.name)
        if ll_match is not None:
            block = int(ll_match.group(1))
            submem = int(ll_match.group(2))
            llmem[(block, submem)] = _parse_hex_file(file)

    if not glmem and not llmem:
        raise ValueError(f"No label-memory hex files found under: {path}")

    return HexSnapshot(name=name, source_dir=path, glmem=glmem, llmem=llmem)


def _collect_sweeps_from_dir(result_dir: Path) -> List[HexSnapshot]:
    """Return HexSnapshot objects for sweep_* subdirs lacking rtl_assignment.json.
    Falls back to the directory itself when no sweep structure exists."""
    sweep_pat = re.compile(r"^sweep_(\d+)$")
    sweep_dirs: List[Tuple[int, Path]] = []
    for child in result_dir.iterdir():
        if not child.is_dir():
            continue
        m = sweep_pat.match(child.name)
        if m is not None:
            sweep_dirs.append((int(m.group(1)), child))

    snapshots: List[HexSnapshot] = []
    if sweep_dirs:
        for sweep_id, sweep_path in sorted(sweep_dirs, key=lambda item: item[0]):
            done_marker = sweep_path / "rtl_assignment.json"
            if done_marker.exists():
                print(f"[INFO] skip {result_dir.name}/sweep_{sweep_id:05d} (already analyzed)")
                continue
            label = f"{result_dir.name}/sweep_{sweep_id:05d}"
            snapshots.append(_load_snapshot_dir(sweep_path, label))
    else:
        if (result_dir / "rtl_assignment.json").exists():
            print(f"[INFO] skip {result_dir.name} (already analyzed)")
        else:
            snapshots.append(_load_snapshot_dir(result_dir, result_dir.name))
    return snapshots


def _discover_result_dirs(parent_dir: Path, base: str, analyze_mode: str) -> List[Path]:
    ts_pat = re.compile(r"^" + re.escape(base) + r"_(\d{8}_\d{6})$")
    batch_pat = re.compile(r"^" + re.escape(base) + r"_s\d+_t\S+$")

    ts_candidates: List[Tuple[str, Path]] = []
    batch_candidates: List[Path] = []
    for child in parent_dir.iterdir():
        if not child.is_dir():
            continue
        m = ts_pat.match(child.name)
        if m:
            ts_candidates.append((m.group(1), child))
        elif batch_pat.match(child.name):
            batch_candidates.append(child)

    if analyze_mode == "scan" and batch_candidates:
        batch_candidates.sort()
        print(f"[INFO] discovered {len(batch_candidates)} batch sample directories matching '{base}_s*_t*'")
        return batch_candidates

    if analyze_mode == "default" and ts_candidates:
        ts_candidates.sort(key=lambda x: x[0], reverse=True)
        chosen_path = ts_candidates[0][1]
        print(f"[INFO] using latest timestamped directory for base '{base}': {chosen_path}")
        return [chosen_path]

    return []


def _dir_has_direct_hex_or_sweeps(path: Path) -> bool:
    sweep_pat = re.compile(r"^sweep_\d+$")
    glmem_pat = re.compile(r"^glmem_submem\d+\.hex$")
    llmem_pat = re.compile(r"^llmem_block\d+_submem\d+\.hex$")

    for child in path.iterdir():
        if child.is_dir() and sweep_pat.match(child.name):
            return True
        if child.is_file() and (glmem_pat.match(child.name) or llmem_pat.match(child.name)):
            return True
    return False


def _result_path_candidates(result_path: Path) -> List[Path]:
    candidates = [result_path]

    parts = result_path.parts
    if "sim" in parts:
        sim_index = parts.index("sim")
        if sim_index + 1 < len(parts) and parts[sim_index + 1] == "result":
            alternate = Path(*parts[:sim_index], "result", *parts[sim_index + 2 :])
            if alternate != result_path:
                candidates.append(alternate)

    return candidates


def _select_snapshots(result_path: Path, preferred_base: Optional[str] = None, analyze_mode: str = "default") -> List[HexSnapshot]:
    last_error: Optional[str] = None
    saw_existing_candidate = False

    for candidate_path in _result_path_candidates(result_path):
        actual_dirs: List[Path] = []

        if candidate_path.exists():
            saw_existing_candidate = True
            if candidate_path.is_file():
                raise ValueError(
                    "Result path must be a directory containing glmem/llmem hex files or sweep_* subdirectories"
                )

            if _dir_has_direct_hex_or_sweeps(candidate_path):
                actual_dirs = [candidate_path]
            else:
                discovery_bases: List[str] = []
                if preferred_base:
                    discovery_bases.append(preferred_base)
                if candidate_path.name not in discovery_bases:
                    discovery_bases.append(candidate_path.name)

                for base in discovery_bases:
                    discovered = _discover_result_dirs(candidate_path, base, analyze_mode)
                    if discovered:
                        actual_dirs = discovered
                        break

                if not actual_dirs:
                    last_error = (
                        f"Result directory exists but has no direct hex/sweep content, and no auto-discovered "
                        f"subdirectories for bases={discovery_bases}: {candidate_path}"
                    )
                    continue
        else:
            # Auto-discover matching directories in parent directory.
            base = candidate_path.name
            discovered = _discover_result_dirs(candidate_path.parent, base, analyze_mode)
            if discovered:
                actual_dirs = discovered
            else:
                last_error = f"Result path does not exist and no auto-discovered directories found: {candidate_path}"
                continue

        snapshots: List[HexSnapshot] = []
        for adir in actual_dirs:
            snapshots.extend(_collect_sweeps_from_dir(adir))

        if snapshots:
            if candidate_path != result_path:
                print(f"[INFO] using alternate result root: {candidate_path}")
            return snapshots

        last_error = f"No unanalyzed snapshots found under: {candidate_path}"

    if saw_existing_candidate:
        return []

    if last_error is not None:
        raise ValueError(last_error)

    raise ValueError(f"Result path could not be resolved: {result_path}")


def _safe_read(values: Optional[List[int]], index: int) -> Optional[int]:
    if values is None:
        return None
    if index < 0:
        return None
    if index >= len(values):
        return None
    return int(values[index])


def _reconstruct_state(
    model_var_count: int,
    spec: LabelInitSpec,
    snapshot: HexSnapshot,
) -> Tuple[np.ndarray, List[str]]:
    var_table: Dict[int, LabelInitVar] = {item.var_id: item for item in spec.vars}
    state = np.full(model_var_count, -1, dtype=np.int64)
    warnings: List[str] = []

    run_info = snapshot.source_dir / "simulation.json"
    broadcast = run_info.is_file() and json.loads(run_info.read_text())["memory"] == "broadcast"
    for var_id in range(model_var_count):
        var = var_table.get(var_id)
        if var is None:
            warnings.append(f"var {var_id}: missing in label_init")
            continue

        if var.is_global and not broadcast:
            submem, subaddr = _decode_submem_address(var.global_vid, spec.glmem_sub_mem_num)
            label = _safe_read(snapshot.glmem.get(submem), subaddr)
            if label is None:
                warnings.append(
                    f"var {var_id}: global vid={var.global_vid} -> (submem={submem}, addr={subaddr}) missing"
                )
                continue
        else:
            submem, subaddr = _decode_submem_address(var.local_vid, spec.llmem_sub_mem_num)
            raw_label = _safe_read(snapshot.llmem.get((var.block_id, submem)), subaddr)
            if raw_label is None:
                label = None
            elif spec.new_lmem_enable:
                label = (int(raw_label) >> 30) & 0xFF
            else:
                label = int(raw_label)
            if label is None:
                warnings.append(
                    f"var {var_id}: local block={var.block_id}, vid={var.local_vid} -> "
                    f"(submem={submem}, addr={subaddr}) missing"
                )
                continue

        state[var_id] = label
        if var.num_labels > 0 and label >= var.num_labels:
            warnings.append(f"var {var_id}: label {label} exceeds num_labels={var.num_labels}")

    if broadcast:
        for block, address, variable in spec.replicas:
            bank, index = _decode_submem_address(address, spec.llmem_sub_mem_num)
            word = _safe_read(snapshot.llmem.get((block, bank)), index)
            if word is None or not 0 <= variable < len(state) or ((word >> 30) & 255) != state[variable]:
                warnings.append(f"Replica disagrees with owner: block={block} address={address} var={variable}")
    return state, warnings


def _dump_assignment(snapshot: HexSnapshot, state: np.ndarray) -> Path:
    out_path = snapshot.source_dir / "rtl_assignment.json"
    payload = {str(i): int(v) for i, v in enumerate(state.tolist())}
    with out_path.open("w", encoding="utf-8") as stream:
        json.dump(payload, stream, ensure_ascii=False, indent=2)
    return out_path


def _dump_mesh_plot(snapshot: HexSnapshot, state: np.ndarray, mesh_ctx: dict) -> Path | None:
    out_path = snapshot.source_dir / "rtl_mesh_state.png"
    title = f"RTL mesh state ({snapshot.name})"
    return export_mesh_state_plot(state, mesh_ctx, out_path, title=title)


def analyze_one_snapshot(
    model_var_count: int,
    app_type: str,
    model,
    energy_sampler: GibbsSampler,
    color_ctx: dict | None,
    mesh_ctx: dict | None,
    maxcut_ctx: dict | None,
    spec: LabelInitSpec,
    snapshot: HexSnapshot,
) -> int:
    state, warnings = _reconstruct_state(model_var_count, spec, snapshot)
    unresolved = int(np.sum(state < 0))
    analysis_log_path = snapshot.source_dir / "analysis.log"

    with analysis_log_path.open("w", encoding="utf-8") as analysis_stream:
        tee_stream = _TeeStream(sys.stdout, analysis_stream)
        with contextlib.redirect_stdout(tee_stream):
            print(f"\n=== Snapshot: {snapshot.name} ({snapshot.source_dir}) ===")
            print(
                f"[INFO] variables={model_var_count}, unresolved={unresolved}, "
                f"glmem_files={len(snapshot.glmem)}, llmem_files={len(snapshot.llmem)}"
            )

            for msg in warnings[:20]:
                print(f"[WARN] {msg}")
            if len(warnings) > 20:
                print(f"[WARN] ... {len(warnings) - 20} more warnings")

            output_json = _dump_assignment(snapshot, state)
            print(f"[INFO] assignment dump: {output_json}")
            print(f"[INFO] analysis log: {analysis_log_path}")

            # Compute total energy of reconstructed snapshot state via the same
            # factor evaluation path used by software Gibbs sampler.
            energy_sampler.state = state.astype(np.int32, copy=True)
            total_energy = float(energy_sampler.compute_total_energy())
            print(f"[INFO] snapshot energy: {total_energy:.6f}")

            if app_type == '3sat':
                cnf_factors = [f for f in model.get_global_factors() if str(f.factor_param).startswith('CNF(')]
                unsat_count = 0
                for factor in cnf_factors:
                    # CNF factor returns 1.0 only for unsatisfied assignment.
                    if float(energy_sampler._evaluate_factor(factor)) > 0.5:
                        unsat_count += 1
                solved = (unsat_count == 0)
                print(
                    f"[INFO] 3sat clauses: total={len(cnf_factors)}, unsat={unsat_count}, "
                    f"sat={len(cnf_factors) - unsat_count}, solved={solved}"
                )

            if app_type == 'color':
                if color_ctx is None:
                    print("[INFO] color_analysis skipped (missing .col data or invalid color model)")
                elif unresolved > 0:
                    print("[INFO] color_analysis skipped (state contains unresolved variables)")
                else:
                    print_color_analysis(state, color_ctx)
            elif app_type == 'mesh':
                if mesh_ctx is None:
                    print("[INFO] mesh_analysis skipped (invalid mesh model)")
                elif unresolved > 0:
                    print("[INFO] mesh_analysis skipped (state contains unresolved variables)")
                else:
                    # mesh_plot = _dump_mesh_plot(snapshot, state, mesh_ctx)
                    # if mesh_plot is not None:
                    #     print(f"[INFO] mesh 2D plot: {mesh_plot}")
                    print("skip plot.")
            elif app_type == 'maxcut':
                if maxcut_ctx is None:
                    print("[INFO] maxcut_analysis skipped (missing Gset instance or invalid maxcut model)")
                elif unresolved > 0:
                    print("[INFO] maxcut_analysis skipped (state contains unresolved variables)")
                else:
                    print_maxcut_analysis(state, maxcut_ctx)
            else:
                print(f"[INFO] app_type={app_type}: no dedicated analysis branch")

    return unresolved + len(warnings)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Analyze RTL simulation result by combining GGIR variable order, "
            "label_init mapping, and dumped llmem/glmem hex data."
        )
    )
    parser.add_argument("ggir", help="Path to GGIR file")
    parser.add_argument("hex_result", help="Path to sim/result directory")
    parser.add_argument("label_init", help="Path to label_init.tmp")
    parser.add_argument(
        "--mode",
        choices=("default", "scan"),
        default="default",
        help="Analyze mode: default prefers timestamped exports, scan prefers batch sample directories",
    )
    args = parser.parse_args()

    ggir_path = Path(args.ggir)
    result_path = Path(args.hex_result)
    label_init_path = Path(args.label_init)

    if not ggir_path.is_file():
        raise FileNotFoundError(f"GGIR file not found: {ggir_path}")
    if not label_init_path.is_file():
        raise FileNotFoundError(f"label_init file not found: {label_init_path}")

    app_type = _infer_app_type_from_ggir_name(ggir_path)
    result_base = _infer_result_base_from_ggir_name(ggir_path)
    print(f"[INFO] inferred app_type from GGIR filename: {app_type}")
    print(f"[INFO] analyze mode: {args.mode}")
    print(f"[INFO] inferred result base from GGIR filename: {result_base}")

    model = load_model(str(ggir_path))
    energy_sampler = GibbsSampler(
        model=model,
        temperature=1.0,
        use_energy=True,
        backend_mode='sequential',
        backend_device='cpu',
    )
    color_ctx = None
    mesh_ctx = None
    maxcut_ctx = None
    if app_type == 'color':
        color_ctx = setup_color_analysis(str(ggir_path), model.num_variables)
    elif app_type == 'mesh':
        mesh_ctx = setup_mesh_analysis(str(ggir_path), model.num_variables)
    elif app_type == 'maxcut':
        maxcut_ctx = setup_maxcut_analysis(str(ggir_path), model.num_variables)

    spec = _load_label_init(label_init_path)
    if model.num_variables != spec.variable_num:
        print(
            f"[WARN] variable count mismatch: ggir={model.num_variables}, label_init={spec.variable_num}"
        )

    snapshots = _select_snapshots(result_path, preferred_base=result_base, analyze_mode=args.mode)
    if not snapshots:
        print("[INFO] no unanalyzed snapshots found (all already have rtl_assignment.json)")
        return 0
    print(f"[INFO] {len(snapshots)} snapshot(s) to analyze")

    total_issues = 0
    for snapshot in snapshots:
        total_issues += analyze_one_snapshot(
            model.num_variables,
            app_type,
            model,
            energy_sampler,
            color_ctx,
            mesh_ctx,
            maxcut_ctx,
            spec,
            snapshot,
        )

    return 0 if total_issues == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
