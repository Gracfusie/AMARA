"""
Numba backend for Gibbs sampling.

Supports deterministic CPU backends:
- sequential: variable-wise updates
- chromatic: color-group updates with group-internal parallel computation
"""

from __future__ import annotations

import itertools
import math
import re
from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np

from .model import CombineOp, FactorType, GraphicalModel

try:
    import numba as nb
except ImportError:  # pragma: no cover
    nb = None

try:
    from numba import cuda
except Exception:  # pragma: no cover
    cuda = None


@dataclass
class BackendMetadata:
    requested_device: str
    resolved_device: str
    mode: str
    num_colors: int


def _parse_assign_lut(param: Optional[str]) -> Optional[np.ndarray]:
    if not param:
        return None
    match = re.match(r'-?D\((\d+)\)\s*(.*)', str(param).strip())
    if not match:
        return None
    payload = match.group(2).strip()
    if not payload:
        return np.array([], dtype=np.float64)
    return np.fromstring(payload, sep=' ', dtype=np.float64)


def _parse_qubo_weight(param: Optional[str]) -> Optional[float]:
    if not param:
        return None
    text = str(param).strip()
    match = re.match(r'QUBO\.Q\(([^)]*)\)', text)
    if match:
        text = match.group(1).strip()
    return float(text)


def _parse_cnf_unsat_bits(param: Optional[str]) -> Optional[List[int]]:
    if not param:
        return None
    text = str(param).strip()
    match = re.match(r'CNF\(([01]+)\)', text)
    if not match:
        return None
    return [int(ch) for ch in match.group(1)]


def _factor_table_values(model: GraphicalModel, factor) -> np.ndarray:
    bases = [model.get_variable(idx).num_labels for idx in factor.variables]
    table_size = int(np.prod(bases, dtype=np.int64)) if bases else 1

    if factor.factor_type == FactorType.DATA:
        lut_values = _parse_assign_lut(factor.factor_param)
        if lut_values is not None:
            if len(lut_values) != table_size:
                raise ValueError(
                    f"Assign LUT size mismatch for factor {factor}: "
                    f"expected {table_size}, got {len(lut_values)}"
                )
            return lut_values
        return np.ones(table_size, dtype=np.float64)

    if factor.factor_type == FactorType.POTTS:
        weight = float(factor.factor_param)
        table = np.zeros(table_size, dtype=np.float64)
        for linear_idx, labels in enumerate(itertools.product(*[range(b) for b in bases])):
            # table[linear_idx] = weight if len(labels) >= 2 and labels[0] == labels[1] else 0.0
            table[linear_idx] = weight if len(labels) >= 2 and labels[0] != labels[1] else 0.0
        return table

    if factor.factor_type == FactorType.CUSTOM:
        param = str(factor.factor_param or '').strip()
        if param.startswith('QUBO.Q'):
            weight = _parse_qubo_weight(param)
            table = np.zeros(table_size, dtype=np.float64)
            for linear_idx, labels in enumerate(itertools.product(*[range(b) for b in bases])):
                if len(labels) == 2:
                    table[linear_idx] = weight * float(labels[0]) * float(labels[1])
            return table
        elif param == 'Lin':
            # Linear pairwise factor: absolute difference between labels
            table = np.zeros(table_size, dtype=np.float64)
            for linear_idx, labels in enumerate(itertools.product(*[range(b) for b in bases])):
                if len(labels) == 2:
                    table[linear_idx] = float(abs(labels[0] - labels[1]))
            return table
        elif param == 'Quad':
            # Quadratic pairwise factor: squared difference between labels
            table = np.zeros(table_size, dtype=np.float64)
            for linear_idx, labels in enumerate(itertools.product(*[range(b) for b in bases])):
                if len(labels) == 2:
                    diff = float(labels[0] - labels[1])
                    table[linear_idx] = diff * diff
            return table
        elif param.startswith('CNF('):
            unsat_bits = _parse_cnf_unsat_bits(param)
            if unsat_bits is None:
                raise ValueError(f"Invalid CNF factor param: {param}")
            if len(unsat_bits) != len(bases):
                raise ValueError(
                    f"CNF factor arity mismatch: expected {len(unsat_bits)}, got {len(bases)}"
                )

            table = np.zeros(table_size, dtype=np.float64)
            for linear_idx, labels in enumerate(itertools.product(*[range(b) for b in bases])):
                hit_unsat = True
                for idx, label in enumerate(labels):
                    if bases[idx] != 2:
                        raise ValueError("CNF factor requires binary variables")
                    if int(label) != unsat_bits[idx]:
                        hit_unsat = False
                        break
                if hit_unsat:
                    table[linear_idx] = 1.0
            return table

    raise ValueError(
        f"Unsupported factor for numba backend: type={factor.factor_type.value}, param={factor.factor_param}"
    )


def _factor_lut_cache_key(factor, bases: List[int]):
    """Return cache key for LUT-sharable factors, or None for per-factor unique LUTs."""
    base_key = tuple(int(b) for b in bases)

    if factor.factor_type == FactorType.POTTS:
        return ('Potts', float(factor.factor_param), base_key)

    if factor.factor_type == FactorType.CUSTOM:
        param = str(factor.factor_param or '').strip()
        if param in ('Lin', 'Quad'):
            return (param, base_key)
        if param.startswith('QUBO.Q'):
            return ('QUBO.Q', float(_parse_qubo_weight(param)), base_key)
        if param.startswith('CNF('):
            unsat_bits = _parse_cnf_unsat_bits(param)
            if unsat_bits is not None:
                return ('CNF', tuple(unsat_bits), base_key)

    # Assign/Data LUT often varies per variable; keep as non-shared by default.
    return None


def _build_numba_structures(model: GraphicalModel) -> Dict[str, np.ndarray]:
    num_vars = model.num_variables
    num_labels = np.array([model.get_variable(i).num_labels for i in range(num_vars)], dtype=np.int32)
    var_is_multiply = np.array(
        [1 if model.get_variable(i).combine_op == CombineOp.MULTIPLY else 0 for i in range(num_vars)],
        dtype=np.int8,
    )
    max_labels = int(np.max(num_labels)) if num_vars > 0 else 0

    factors = model.get_global_factors()
    num_factors = len(factors)
    max_arity = max((len(f.variables) for f in factors), default=0)

    factor_arities = np.zeros(num_factors, dtype=np.int32)
    factor_vars = np.full((num_factors, max_arity), -1, dtype=np.int32)
    factor_strides = np.zeros((num_factors, max_arity), dtype=np.int32)
    factor_offsets = np.zeros(num_factors, dtype=np.int32)

    factor_sizes = np.zeros(num_factors, dtype=np.int32)
    lut_offset_cache: Dict[tuple, int] = {}
    unique_lut_chunks: List[tuple[int, np.ndarray]] = []
    flat_values_len = 0

    for factor_idx, factor in enumerate(factors):
        arity = len(factor.variables)
        factor_arities[factor_idx] = arity
        bases = [model.get_variable(v).num_labels for v in factor.variables]

        is_assign_lut = (factor.factor_type == FactorType.DATA and _parse_assign_lut(factor.factor_param) is not None)
        strides = [1] * arity
        if arity > 0:
            if is_assign_lut:
                # GGIR Assign data is flattened with first variable fastest.
                running = 1
                for p in range(arity):
                    strides[p] = running
                    running *= bases[p]
            else:
                # Generated analytic tables (Potts/Lin/Quad/QUBO) keep last variable fastest.
                running = 1
                for p in range(arity - 1, -1, -1):
                    strides[p] = running
                    running *= bases[p]

        for p, var_idx in enumerate(factor.variables):
            factor_vars[factor_idx, p] = var_idx
            factor_strides[factor_idx, p] = strides[p]

        lut_key = _factor_lut_cache_key(factor, bases)
        if lut_key is not None and lut_key in lut_offset_cache:
            table_offset = lut_offset_cache[lut_key]
            table_size = int(np.prod(bases, dtype=np.int64)) if bases else 1
            factor_offsets[factor_idx] = table_offset
            factor_sizes[factor_idx] = table_size
            continue

        table_values = _factor_table_values(model, factor)
        table_size = len(table_values)
        table_offset = flat_values_len

        factor_offsets[factor_idx] = table_offset
        factor_sizes[factor_idx] = table_size
        unique_lut_chunks.append((table_offset, table_values))
        flat_values_len += table_size

        if lut_key is not None:
            lut_offset_cache[lut_key] = table_offset

    factor_values_flat = np.zeros(flat_values_len, dtype=np.float64)
    for table_offset, table_values in unique_lut_chunks:
        table_size = len(table_values)
        factor_values_flat[table_offset:table_offset + table_size] = table_values

    # Build variable -> factor adjacency with two NumPy-friendly passes to avoid
    # very large Python list-of-lists overhead on large MRFSM instances.
    var_ref_counts = np.zeros(num_vars, dtype=np.int32)
    for factor_idx in range(num_factors):
        arity = factor_arities[factor_idx]
        for p in range(arity):
            var_idx = factor_vars[factor_idx, p]
            var_ref_counts[var_idx] += 1

    var_factor_offsets = np.zeros(num_vars + 1, dtype=np.int32)
    var_factor_offsets[1:] = np.cumsum(var_ref_counts, dtype=np.int32)

    total_refs = int(var_factor_offsets[-1])
    var_factor_indices = np.zeros(total_refs, dtype=np.int32)
    write_pos = var_factor_offsets[:-1].copy()

    for factor_idx in range(num_factors):
        arity = factor_arities[factor_idx]
        for p in range(arity):
            var_idx = factor_vars[factor_idx, p]
            pos = write_pos[var_idx]
            var_factor_indices[pos] = factor_idx
            write_pos[var_idx] = pos + 1

    return {
        'num_labels': num_labels,
        'var_is_multiply': var_is_multiply,
        'max_labels': np.int32(max_labels),
        'factor_arities': factor_arities,
        'factor_vars': factor_vars,
        'factor_strides': factor_strides,
        'factor_offsets': factor_offsets,
        'factor_values_flat': factor_values_flat,
        'var_factor_offsets': var_factor_offsets,
        'var_factor_indices': var_factor_indices,
    }


def _build_hw_factor_values(factor_values_flat: np.ndarray, fix_frac_bits: int) -> np.ndarray:
    scale = float(1 << int(fix_frac_bits))
    return np.rint(factor_values_flat * scale).astype(np.int64)


def _build_hw_log_factor_values(
    factor_values_flat: np.ndarray,
    fix_frac_bits: int,
) -> np.ndarray:
    safe = np.maximum(factor_values_flat, 1e-300)
    log_values = np.log(safe)
    scale = float(1 << int(fix_frac_bits))
    return np.rint(log_values * scale).astype(np.int64)


def _build_hw_var_factor_shift_bias_fix(
    var_factor_offsets: np.ndarray,
    var_is_multiply: np.ndarray,
    fix_int_bits: int,
    fix_frac_bits: int,
    enabled: bool,
) -> np.ndarray:
    total_refs = int(var_factor_offsets[-1]) if len(var_factor_offsets) > 0 else 0
    out = np.zeros(total_refs, dtype=np.int64)
    if not enabled:
        return out

    lsb = 1.0 / float(1 << int(fix_frac_bits))
    total_budget = float(1 << int(fix_int_bits))
    scale = float(1 << int(fix_frac_bits))

    num_vars = max(0, len(var_factor_offsets) - 1)
    for var_idx in range(num_vars):
        if var_is_multiply[var_idx] == 0:
            continue
        start = int(var_factor_offsets[var_idx])
        end = int(var_factor_offsets[var_idx + 1])
        factor_count = max(1, end - start)
        per_factor_bias = (total_budget / float(factor_count)) - lsb
        if per_factor_bias < 0.0:
            per_factor_bias = 0.0
        per_factor_bias_fix = np.int64(np.rint(per_factor_bias * scale))
        for ref_idx in range(start, end):
            out[ref_idx] = per_factor_bias_fix
    return out


if nb is not None:
    @nb.njit(cache=True)
    def _sample_label_from_prob(scores, label_count, rand_u):
        probs_sum = 0.0
        for lbl in range(label_count):
            probs_sum += scores[lbl]

        if probs_sum <= 0.0:
            return int(min(label_count - 1, int(rand_u * label_count)))

        cdf = 0.0
        inv_sum = 1.0 / probs_sum
        for lbl in range(label_count):
            cdf += scores[lbl] * inv_sum
            if rand_u <= cdf:
                return lbl
        return label_count - 1

    @nb.njit(cache=True)
    def _sample_label_from_energy(energies, label_count, temperature, rand_u, max_config):
        inv_t = 1.0 / max(temperature, 1e-12)
        sign = 1.0 if max_config else -1.0
        max_log_prob = sign * energies[0] * inv_t
        for lbl in range(1, label_count):
            lp = sign * energies[lbl] * inv_t
            if lp > max_log_prob:
                max_log_prob = lp

        probs_sum = 0.0
        for lbl in range(label_count):
            lp = sign * energies[lbl] * inv_t
            probs_sum += np.exp(lp - max_log_prob)

        cdf = 0.0
        for lbl in range(label_count):
            lp = sign * energies[lbl] * inv_t
            p = np.exp(lp - max_log_prob) / probs_sum
            cdf += p
            if rand_u <= cdf:
                return lbl
        return label_count - 1


    @nb.njit(cache=True)
    def _conditional_score_for_label(
        var_index,
        candidate_label,
        state,
        var_is_multiply,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
    ):
        total = 1.0 if var_is_multiply[var_index] != 0 else 0.0
        start = var_factor_offsets[var_index]
        end = var_factor_offsets[var_index + 1]

        for ref_idx in range(start, end):
            factor_idx = var_factor_indices[ref_idx]
            arity = factor_arities[factor_idx]
            lut_index = factor_offsets[factor_idx]

            for p in range(arity):
                fv = factor_vars[factor_idx, p]
                lbl = candidate_label if fv == var_index else state[fv]
                lut_index += lbl * factor_strides[factor_idx, p]

            if var_is_multiply[var_index] != 0:
                total *= factor_values_flat[lut_index]
            else:
                total += factor_values_flat[lut_index]

        return total


    @nb.njit(cache=True)
    def _conditional_energy_for_label_fix(
        var_index,
        candidate_label,
        state,
        var_is_multiply,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        factor_values_flat_log_fix,
        var_factor_shift_bias_fix,
        fix_min,
        fix_max,
    ):
        total = np.int64(0)
        start = var_factor_offsets[var_index]
        end = var_factor_offsets[var_index + 1]

        for ref_idx in range(start, end):
            factor_idx = var_factor_indices[ref_idx]
            arity = factor_arities[factor_idx]
            lut_index = factor_offsets[factor_idx]

            for p in range(arity):
                fv = factor_vars[factor_idx, p]
                lbl = candidate_label if fv == var_index else state[fv]
                lut_index += lbl * factor_strides[factor_idx, p]

            if var_is_multiply[var_index] != 0:
                total += factor_values_flat_log_fix[lut_index] + var_factor_shift_bias_fix[ref_idx]
            else:
                total += factor_values_flat_fix[lut_index]
            if total > fix_max:
                total = fix_max
            elif total < fix_min:
                total = fix_min

        return total


    @nb.njit(cache=True)
    def _sample_gumbel_fix_from_u(u, gumbel_lut_fix, gumbel_entry_count):
        lut_index = u >> 2
        linear_interp = u & 0b11

        lower = gumbel_lut_fix[lut_index]
        upper_idx = lut_index + 1
        if upper_idx > gumbel_entry_count:
            upper_idx = gumbel_entry_count
        upper = gumbel_lut_fix[upper_idx]

        if linear_interp == 0b00:
            return lower
        if linear_interp == 0b01:
            inter1 = (lower + upper) >> 1
            return (lower + inter1) >> 1
        if linear_interp == 0b10:
            return (lower + upper) >> 1
        inter0 = (lower + upper) >> 1
        return (inter0 + upper) >> 1


    @nb.njit(cache=True)
    def sequential_sweep_numba(
        state,
        random_u,
        temperature,
        max_config,
        use_energy,
        num_labels,
        var_is_multiply,
        max_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
    ):
        energies = np.empty(max_labels, dtype=np.float64)
        for var_idx in range(len(state)):
            label_count = num_labels[var_idx]
            for lbl in range(label_count):
                energies[lbl] = _conditional_score_for_label(
                    var_idx,
                    lbl,
                    state,
                    var_is_multiply,
                    var_factor_offsets,
                    var_factor_indices,
                    factor_arities,
                    factor_vars,
                    factor_strides,
                    factor_offsets,
                    factor_values_flat,
                )
            if var_is_multiply[var_idx] != 0 or not use_energy:
                state[var_idx] = _sample_label_from_prob(
                    energies,
                    label_count,
                    random_u[var_idx],
                )
            else:
                state[var_idx] = _sample_label_from_energy(
                    energies,
                    label_count,
                    temperature,
                    random_u[var_idx],
                    max_config,
                )


    @nb.njit(cache=True)
    def sequential_sweep_numba_hw(
        state,
        random_u_hw,
        temperature,
        max_config,
        num_labels,
        var_is_multiply,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        factor_values_flat_log_fix,
        var_factor_shift_bias_fix,
        fix_min,
        fix_max,
        gumbel_lut_fix,
        gumbel_entry_count,
    ):
        denom = 1.0 + temperature
        if -1e-12 < denom < 1e-12:
            denom = 1e-12
        coeff = temperature / denom
        coeff_64 = int(64.0 * coeff)

        for var_idx in range(len(state)):
            label_count = num_labels[var_idx]
            best_label = 0
            best_score = np.int64(0)

            for lbl in range(label_count):
                energy_fix = _conditional_energy_for_label_fix(
                    var_idx,
                    lbl,
                    state,
                    var_is_multiply,
                    var_factor_offsets,
                    var_factor_indices,
                    factor_arities,
                    factor_vars,
                    factor_strides,
                    factor_offsets,
                    factor_values_flat_fix,
                    factor_values_flat_log_fix,
                    var_factor_shift_bias_fix,
                    fix_min,
                    fix_max,
                )
                g_fix = _sample_gumbel_fix_from_u(
                    random_u_hw[var_idx, lbl],
                    gumbel_lut_fix,
                    gumbel_entry_count,
                )

                if var_is_multiply[var_idx] != 0:
                    # BN probability mode has no temperature: pure Gumbel-max in log-domain.
                    score = energy_fix + g_fix
                else:
                    # Energy mode: use configured temperature
                    score_mix = energy_fix * (64 - coeff_64) + g_fix * coeff_64
                    score = (score_mix + 32) >> 6

                if lbl == 0:
                    best_score = score
                    best_label = 0
                elif var_is_multiply[var_idx] != 0 or max_config:
                    if score > best_score:
                        best_score = score
                        best_label = lbl
                else:
                    if score < best_score:
                        best_score = score
                        best_label = lbl

            state[var_idx] = best_label


    @nb.njit(parallel=True, cache=True)
    def chromatic_group_compute_numba_hw(
        state_snapshot,
        group_vars,
        random_u_hw,
        temperature,
        max_config,
        num_labels,
        var_is_multiply,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        factor_values_flat_log_fix,
        var_factor_shift_bias_fix,
        fix_min,
        fix_max,
        gumbel_lut_fix,
        gumbel_entry_count,
    ):
        outputs = np.empty(len(group_vars), dtype=np.int32)

        denom = 1.0 + temperature
        if -1e-12 < denom < 1e-12:
            denom = 1e-12
        coeff = temperature / denom
        coeff_64 = int(64.0 * coeff)

        for i in nb.prange(len(group_vars)):
            var_idx = group_vars[i]
            label_count = num_labels[var_idx]
            best_label = 0
            best_score = np.int64(0)

            for lbl in range(label_count):
                energy_fix = _conditional_energy_for_label_fix(
                    var_idx,
                    lbl,
                    state_snapshot,
                    var_is_multiply,
                    var_factor_offsets,
                    var_factor_indices,
                    factor_arities,
                    factor_vars,
                    factor_strides,
                    factor_offsets,
                    factor_values_flat_fix,
                    factor_values_flat_log_fix,
                    var_factor_shift_bias_fix,
                    fix_min,
                    fix_max,
                )
                g_fix = _sample_gumbel_fix_from_u(
                    random_u_hw[var_idx, lbl],
                    gumbel_lut_fix,
                    gumbel_entry_count,
                )

                if var_is_multiply[var_idx] != 0:
                    # BN probability mode has no temperature: pure Gumbel-max in log-domain.
                    score = energy_fix + g_fix
                else:
                    # Energy mode: use configured temperature
                    score_mix = energy_fix * (64 - coeff_64) + g_fix * coeff_64
                    score = (score_mix + 32) >> 6

                if lbl == 0:
                    best_score = score
                    best_label = 0
                elif var_is_multiply[var_idx] != 0 or max_config:
                    if score > best_score:
                        best_score = score
                        best_label = lbl
                else:
                    if score < best_score:
                        best_score = score
                        best_label = lbl

            outputs[i] = best_label
        return outputs


    @nb.njit(parallel=True, cache=True)
    def chromatic_group_compute_numba(
        state_snapshot,
        group_vars,
        random_u,
        temperature,
        max_config,
        use_energy,
        num_labels,
        var_is_multiply,
        max_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
    ):
        outputs = np.empty(len(group_vars), dtype=np.int32)
        for i in nb.prange(len(group_vars)):
            var_idx = group_vars[i]
            label_count = num_labels[var_idx]
            energies = np.empty(max_labels, dtype=np.float64)
            for lbl in range(label_count):
                energies[lbl] = _conditional_score_for_label(
                    var_idx,
                    lbl,
                    state_snapshot,
                    var_is_multiply,
                    var_factor_offsets,
                    var_factor_indices,
                    factor_arities,
                    factor_vars,
                    factor_strides,
                    factor_offsets,
                    factor_values_flat,
                )
            if var_is_multiply[var_idx] != 0 or not use_energy:
                outputs[i] = _sample_label_from_prob(
                    energies,
                    label_count,
                    random_u[var_idx],
                )
            else:
                outputs[i] = _sample_label_from_energy(
                    energies,
                    label_count,
                    temperature,
                    random_u[var_idx],
                    max_config,
                )
        return outputs


    @nb.njit(parallel=True, cache=True)
    def chromatic_group_compute_numba_batched(
        state_snapshot_batched,
        group_vars,
        random_u_batched,
        temperatures,
        max_config,
        use_energy,
        num_labels,
        var_is_multiply,
        max_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
    ):
        chain_count = state_snapshot_batched.shape[0]
        group_size = len(group_vars)
        outputs = np.empty((chain_count, group_size), dtype=np.int32)

        total_work = chain_count * group_size
        for work_idx in nb.prange(total_work):
            chain_idx = work_idx // group_size
            group_pos = work_idx % group_size

            var_idx = group_vars[group_pos]
            label_count = num_labels[var_idx]
            energies = np.empty(max_labels, dtype=np.float64)
            chain_state = state_snapshot_batched[chain_idx]

            for lbl in range(label_count):
                energies[lbl] = _conditional_score_for_label(
                    var_idx,
                    lbl,
                    chain_state,
                    var_is_multiply,
                    var_factor_offsets,
                    var_factor_indices,
                    factor_arities,
                    factor_vars,
                    factor_strides,
                    factor_offsets,
                    factor_values_flat,
                )

            if var_is_multiply[var_idx] != 0 or not use_energy:
                outputs[chain_idx, group_pos] = _sample_label_from_prob(
                    energies,
                    label_count,
                    random_u_batched[chain_idx, var_idx],
                )
            else:
                outputs[chain_idx, group_pos] = _sample_label_from_energy(
                    energies,
                    label_count,
                    temperatures[chain_idx],
                    random_u_batched[chain_idx, var_idx],
                    max_config,
                )

        return outputs


    @nb.njit(parallel=True, cache=True)
    def chromatic_group_compute_numba_hw_batched(
        state_snapshot_batched,
        group_vars,
        random_u_hw_batched,
        temperatures,
        max_config,
        num_labels,
        var_is_multiply,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        factor_values_flat_log_fix,
        var_factor_shift_bias_fix,
        fix_min,
        fix_max,
        gumbel_lut_fix,
        gumbel_entry_count,
    ):
        chain_count = state_snapshot_batched.shape[0]
        group_size = len(group_vars)
        outputs = np.empty((chain_count, group_size), dtype=np.int32)

        total_work = chain_count * group_size
        for work_idx in nb.prange(total_work):
            chain_idx = work_idx // group_size
            group_pos = work_idx % group_size

            var_idx = group_vars[group_pos]
            label_count = num_labels[var_idx]

            denom = 1.0 + temperatures[chain_idx]
            if -1e-12 < denom < 1e-12:
                denom = 1e-12
            coeff = temperatures[chain_idx] / denom
            coeff_64 = int(64.0 * coeff)

            best_label = 0
            best_score = np.int64(0)
            chain_state = state_snapshot_batched[chain_idx]

            for lbl in range(label_count):
                energy_fix = _conditional_energy_for_label_fix(
                    var_idx,
                    lbl,
                    chain_state,
                    var_is_multiply,
                    var_factor_offsets,
                    var_factor_indices,
                    factor_arities,
                    factor_vars,
                    factor_strides,
                    factor_offsets,
                    factor_values_flat_fix,
                    factor_values_flat_log_fix,
                    var_factor_shift_bias_fix,
                    fix_min,
                    fix_max,
                )
                g_fix = _sample_gumbel_fix_from_u(
                    random_u_hw_batched[chain_idx, var_idx, lbl],
                    gumbel_lut_fix,
                    gumbel_entry_count,
                )

                if var_is_multiply[var_idx] != 0:
                    # BN probability mode has no temperature: pure Gumbel-max in log-domain.
                    score = energy_fix + g_fix
                else:
                    # Energy mode: use configured temperature
                    score_mix = energy_fix * (64 - coeff_64) + g_fix * coeff_64
                    score = (score_mix + 32) >> 6

                if lbl == 0:
                    best_score = score
                    best_label = 0
                elif var_is_multiply[var_idx] != 0 or max_config:
                    if score > best_score:
                        best_score = score
                        best_label = lbl
                else:
                    if score < best_score:
                        best_score = score
                        best_label = lbl

            outputs[chain_idx, group_pos] = best_label

        return outputs


    @nb.njit(parallel=True, cache=True)
    def apply_group_updates_numba_batched(state_batched, group_vars, outputs_batched):
        chain_count = state_batched.shape[0]
        group_size = len(group_vars)
        total_work = chain_count * group_size

        for work_idx in nb.prange(total_work):
            chain_idx = work_idx // group_size
            group_pos = work_idx % group_size
            var_idx = group_vars[group_pos]
            state_batched[chain_idx, var_idx] = outputs_batched[chain_idx, group_pos]


if nb is not None and cuda is not None:
    @cuda.jit(device=True)
    def _conditional_energy_for_label_cuda(
        var_index,
        candidate_label,
        state,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
    ):
        total = 0.0
        start = var_factor_offsets[var_index]
        end = var_factor_offsets[var_index + 1]

        for ref_idx in range(start, end):
            factor_idx = var_factor_indices[ref_idx]
            arity = factor_arities[factor_idx]
            lut_index = factor_offsets[factor_idx]

            for p in range(arity):
                fv = factor_vars[factor_idx, p]
                lbl = candidate_label if fv == var_index else state[fv]
                lut_index += lbl * factor_strides[factor_idx, p]

            total += factor_values_flat[lut_index]

        return total


    @cuda.jit(device=True)
    def _conditional_energy_for_label_fix_cuda(
        var_index,
        candidate_label,
        state,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        fix_min,
        fix_max,
    ):
        total = 0
        start = var_factor_offsets[var_index]
        end = var_factor_offsets[var_index + 1]

        for ref_idx in range(start, end):
            factor_idx = var_factor_indices[ref_idx]
            arity = factor_arities[factor_idx]
            lut_index = factor_offsets[factor_idx]

            for p in range(arity):
                fv = factor_vars[factor_idx, p]
                lbl = candidate_label if fv == var_index else state[fv]
                lut_index += lbl * factor_strides[factor_idx, p]

            total += factor_values_flat_fix[lut_index]
            if total > fix_max:
                total = fix_max
            elif total < fix_min:
                total = fix_min

        return total


    @cuda.jit(device=True)
    def _conditional_energy_for_label_cuda_batched(
        chain_idx,
        var_index,
        candidate_label,
        state_batched,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
    ):
        total = 0.0
        start = var_factor_offsets[var_index]
        end = var_factor_offsets[var_index + 1]

        for ref_idx in range(start, end):
            factor_idx = var_factor_indices[ref_idx]
            arity = factor_arities[factor_idx]
            lut_index = factor_offsets[factor_idx]

            for p in range(arity):
                fv = factor_vars[factor_idx, p]
                lbl = candidate_label if fv == var_index else state_batched[chain_idx, fv]
                lut_index += lbl * factor_strides[factor_idx, p]

            total += factor_values_flat[lut_index]

        return total


    @cuda.jit(device=True)
    def _conditional_energy_for_label_fix_cuda_batched(
        chain_idx,
        var_index,
        candidate_label,
        state_batched,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        fix_min,
        fix_max,
    ):
        total = 0
        start = var_factor_offsets[var_index]
        end = var_factor_offsets[var_index + 1]

        for ref_idx in range(start, end):
            factor_idx = var_factor_indices[ref_idx]
            arity = factor_arities[factor_idx]
            lut_index = factor_offsets[factor_idx]

            for p in range(arity):
                fv = factor_vars[factor_idx, p]
                lbl = candidate_label if fv == var_index else state_batched[chain_idx, fv]
                lut_index += lbl * factor_strides[factor_idx, p]

            total += factor_values_flat_fix[lut_index]
            if total > fix_max:
                total = fix_max
            elif total < fix_min:
                total = fix_min

        return total


    @cuda.jit(device=True)
    def _sample_gumbel_fix_from_u_cuda(u, gumbel_lut_fix, gumbel_entry_count):
        lut_index = u >> 2
        linear_interp = u & 0b11

        lower = gumbel_lut_fix[lut_index]
        upper_idx = lut_index + 1
        if upper_idx > gumbel_entry_count:
            upper_idx = gumbel_entry_count
        upper = gumbel_lut_fix[upper_idx]

        if linear_interp == 0b00:
            return lower
        if linear_interp == 0b01:
            inter1 = (lower + upper) >> 1
            return (lower + inter1) >> 1
        if linear_interp == 0b10:
            return (lower + upper) >> 1
        inter0 = (lower + upper) >> 1
        return (inter0 + upper) >> 1


    @cuda.jit
    def chromatic_group_compute_cuda(
        state,
        group_vars,
        random_u,
        temperature,
        max_config,
        num_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
        outputs,
    ):
        i = cuda.grid(1)
        if i >= len(group_vars):
            return

        var_idx = group_vars[i]
        label_count = num_labels[var_idx]

        safe_t = temperature
        if safe_t < 1e-12:
            safe_t = 1e-12
        inv_t = 1.0 / safe_t
        sign = 1.0 if max_config != 0 else -1.0

        max_log_prob = sign * _conditional_energy_for_label_cuda(
            var_idx,
            0,
            state,
            var_factor_offsets,
            var_factor_indices,
            factor_arities,
            factor_vars,
            factor_strides,
            factor_offsets,
            factor_values_flat,
        ) * inv_t

        for lbl in range(1, label_count):
            lp = sign * _conditional_energy_for_label_cuda(
                var_idx,
                lbl,
                state,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat,
            ) * inv_t
            if lp > max_log_prob:
                max_log_prob = lp

        probs_sum = 0.0
        for lbl in range(label_count):
            lp = sign * _conditional_energy_for_label_cuda(
                var_idx,
                lbl,
                state,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat,
            ) * inv_t
            probs_sum += math.exp(lp - max_log_prob)

        cdf = 0.0
        target = random_u[var_idx]
        selected = label_count - 1
        for lbl in range(label_count):
            lp = sign * _conditional_energy_for_label_cuda(
                var_idx,
                lbl,
                state,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat,
            ) * inv_t
            cdf += math.exp(lp - max_log_prob) / probs_sum
            if target <= cdf:
                selected = lbl
                break

        outputs[i] = selected


    @cuda.jit
    def chromatic_group_compute_cuda_hw(
        state,
        group_vars,
        random_u_hw,
        temperature,
        max_config,
        num_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        fix_min,
        fix_max,
        gumbel_lut_fix,
        gumbel_entry_count,
        outputs,
    ):
        i = cuda.grid(1)
        if i >= len(group_vars):
            return

        var_idx = group_vars[i]
        label_count = num_labels[var_idx]

        denom = 1.0 + temperature
        if -1e-12 < denom < 1e-12:
            denom = 1e-12
        coeff = temperature / denom
        coeff_64 = int(64.0 * coeff)

        best_label = 0
        best_score = 0
        initialized = 0

        for lbl in range(label_count):
            energy_fix = _conditional_energy_for_label_fix_cuda(
                var_idx,
                lbl,
                state,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat_fix,
                fix_min,
                fix_max,
            )
            g_fix = _sample_gumbel_fix_from_u_cuda(
                random_u_hw[var_idx, lbl],
                gumbel_lut_fix,
                gumbel_entry_count,
            )
            score_mix = energy_fix * (64 - coeff_64) + g_fix * coeff_64
            score = (score_mix + 32) >> 6

            if initialized == 0:
                best_score = score
                best_label = lbl
                initialized = 1
            elif max_config != 0:
                if score > best_score:
                    best_score = score
                    best_label = lbl
            else:
                if score < best_score:
                    best_score = score
                    best_label = lbl

        outputs[i] = best_label


    @cuda.jit
    def apply_group_updates_cuda(state, group_vars, outputs):
        i = cuda.grid(1)
        if i >= len(group_vars):
            return
        state[group_vars[i]] = outputs[i]


    @cuda.jit
    def chromatic_group_compute_cuda_batched(
        state_batched,
        group_vars,
        random_u_batched,
        temperatures,
        max_config,
        num_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat,
        outputs_batched,
    ):
        chain_count = state_batched.shape[0]
        group_size = len(group_vars)
        total_work = chain_count * group_size

        work_idx = cuda.grid(1)
        if work_idx >= total_work:
            return

        chain_idx = work_idx // group_size
        group_pos = work_idx % group_size

        var_idx = group_vars[group_pos]
        label_count = num_labels[var_idx]

        safe_t = temperatures[chain_idx]
        if safe_t < 1e-12:
            safe_t = 1e-12
        inv_t = 1.0 / safe_t
        sign = 1.0 if max_config != 0 else -1.0

        max_log_prob = sign * _conditional_energy_for_label_cuda_batched(
            chain_idx,
            var_idx,
            0,
            state_batched,
            var_factor_offsets,
            var_factor_indices,
            factor_arities,
            factor_vars,
            factor_strides,
            factor_offsets,
            factor_values_flat,
        ) * inv_t

        for lbl in range(1, label_count):
            lp = sign * _conditional_energy_for_label_cuda_batched(
                chain_idx,
                var_idx,
                lbl,
                state_batched,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat,
            ) * inv_t
            if lp > max_log_prob:
                max_log_prob = lp

        probs_sum = 0.0
        for lbl in range(label_count):
            lp = sign * _conditional_energy_for_label_cuda_batched(
                chain_idx,
                var_idx,
                lbl,
                state_batched,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat,
            ) * inv_t
            probs_sum += math.exp(lp - max_log_prob)

        cdf = 0.0
        target = random_u_batched[chain_idx, var_idx]
        selected = label_count - 1
        for lbl in range(label_count):
            lp = sign * _conditional_energy_for_label_cuda_batched(
                chain_idx,
                var_idx,
                lbl,
                state_batched,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat,
            ) * inv_t
            cdf += math.exp(lp - max_log_prob) / probs_sum
            if target <= cdf:
                selected = lbl
                break

        outputs_batched[chain_idx, group_pos] = selected


    @cuda.jit
    def apply_group_updates_cuda_batched(state_batched, group_vars, outputs_batched):
        chain_count = state_batched.shape[0]
        group_size = len(group_vars)
        total_work = chain_count * group_size

        work_idx = cuda.grid(1)
        if work_idx >= total_work:
            return

        chain_idx = work_idx // group_size
        group_pos = work_idx % group_size
        state_batched[chain_idx, group_vars[group_pos]] = outputs_batched[chain_idx, group_pos]


    @cuda.jit
    def chromatic_group_compute_cuda_hw_batched(
        state_batched,
        group_vars,
        random_u_hw_batched,
        temperatures,
        max_config,
        num_labels,
        var_factor_offsets,
        var_factor_indices,
        factor_arities,
        factor_vars,
        factor_strides,
        factor_offsets,
        factor_values_flat_fix,
        fix_min,
        fix_max,
        gumbel_lut_fix,
        gumbel_entry_count,
        outputs_batched,
    ):
        chain_count = state_batched.shape[0]
        group_size = len(group_vars)
        total_work = chain_count * group_size

        work_idx = cuda.grid(1)
        if work_idx >= total_work:
            return

        chain_idx = work_idx // group_size
        group_pos = work_idx % group_size

        var_idx = group_vars[group_pos]
        label_count = num_labels[var_idx]

        denom = 1.0 + temperatures[chain_idx]
        if -1e-12 < denom < 1e-12:
            denom = 1e-12
        coeff = temperatures[chain_idx] / denom
        coeff_64 = int(64.0 * coeff)

        best_label = 0
        best_score = 0
        initialized = 0

        for lbl in range(label_count):
            energy_fix = _conditional_energy_for_label_fix_cuda_batched(
                chain_idx,
                var_idx,
                lbl,
                state_batched,
                var_factor_offsets,
                var_factor_indices,
                factor_arities,
                factor_vars,
                factor_strides,
                factor_offsets,
                factor_values_flat_fix,
                fix_min,
                fix_max,
            )
            g_fix = _sample_gumbel_fix_from_u_cuda(
                random_u_hw_batched[chain_idx, var_idx, lbl],
                gumbel_lut_fix,
                gumbel_entry_count,
            )
            score_mix = energy_fix * (64 - coeff_64) + g_fix * coeff_64
            score = (score_mix + 32) >> 6

            if initialized == 0:
                best_score = score
                best_label = lbl
                initialized = 1
            elif max_config != 0:
                if score > best_score:
                    best_score = score
                    best_label = lbl
            else:
                if score < best_score:
                    best_score = score
                    best_label = lbl

        outputs_batched[chain_idx, group_pos] = best_label


class NumbaBackendSampler:
    """Numba backend object used by GibbsSampler."""

    def __init__(
        self,
        model: GraphicalModel,
        mode: str = 'sequential',
        requested_device: str = 'cpu',
        max_config: bool = False,
        use_energy: bool = True,
        hw_prob_log_shift: float = 8.0,
        hw_shift_bias_enabled: bool = False,
        sampler_mode: str = 'sw',
        fix_signed: bool = True,
        fix_int_bits: int = 7,
        fix_frac_bits: int = 8,
        gumbel_u_width: int = 8,
        gumbel_entry_count: int = 64,
        gumbel_lut_fix: Optional[np.ndarray] = None,
    ):
        if nb is None:
            raise ImportError('numba is required for NumbaBackendSampler')
        if mode not in ('sequential', 'chromatic'):
            raise ValueError(f'Unsupported backend mode: {mode}')
        if sampler_mode not in ('sw', 'hw'):
            raise ValueError(f'Unsupported sampler_mode: {sampler_mode}')

        self.model = model
        self.sampler_mode = sampler_mode
        self.mode = mode
        self.requested_device = requested_device
        self.max_config = bool(max_config)
        self.use_energy = bool(use_energy)
        self.hw_prob_log_shift = float(hw_prob_log_shift)
        self.hw_shift_bias_enabled = bool(hw_shift_bias_enabled)
        self.resolved_device = 'cpu'
        self._structures = _build_numba_structures(model)
        self.use_energy = bool(use_energy)
        self._hw_enabled = self.sampler_mode == 'hw'

        self._fix_signed = bool(fix_signed)
        self._fix_int_bits = int(fix_int_bits)
        self._fix_frac_bits = int(fix_frac_bits)
        self._fix_total_bits = (1 if self._fix_signed else 0) + self._fix_int_bits + self._fix_frac_bits
        if self._fix_signed:
            self._fix_min = np.int64(-(1 << (self._fix_total_bits - 1)))
            self._fix_max = np.int64((1 << (self._fix_total_bits - 1)) - 1)
        else:
            self._fix_min = np.int64(0)
            self._fix_max = np.int64((1 << self._fix_total_bits) - 1)

        self._gumbel_u_width = int(gumbel_u_width)
        self._gumbel_entry_count = int(gumbel_entry_count)
        if gumbel_lut_fix is None:
            self._gumbel_lut_fix = np.zeros(self._gumbel_entry_count + 1, dtype=np.int64)
        else:
            self._gumbel_lut_fix = np.asarray(gumbel_lut_fix, dtype=np.int64)
            if self._gumbel_lut_fix.ndim != 1:
                raise ValueError('gumbel_lut_fix must be a 1D array')
            if len(self._gumbel_lut_fix) != self._gumbel_entry_count + 1:
                raise ValueError(
                    f'gumbel_lut_fix size mismatch: expected {self._gumbel_entry_count + 1}, '
                    f'got {len(self._gumbel_lut_fix)}'
                )

        if self._hw_enabled:
            self._factor_values_flat_fix = _build_hw_factor_values(
                self._structures['factor_values_flat'],
                self._fix_frac_bits,
            )
            self._factor_values_flat_log_fix = _build_hw_log_factor_values(
                self._structures['factor_values_flat'],
                self._fix_frac_bits,
            )
            self._var_factor_shift_bias_fix = _build_hw_var_factor_shift_bias_fix(
                self._structures['var_factor_offsets'],
                self._structures['var_is_multiply'],
                self._fix_int_bits,
                self._fix_frac_bits,
                self.hw_shift_bias_enabled,
            )
        else:
            self._factor_values_flat_fix = None
            self._factor_values_flat_log_fix = None
            self._var_factor_shift_bias_fix = None
        self._color_groups = [
            np.array(group, dtype=np.int32)
            for group in model.get_color_groups()
            if len(group) > 0
        ]
        self._cuda_enabled = False
        self._gpu_structures: Dict[str, object] = {}
        self._gpu_color_groups: List[object] = []
        self._gpu_outputs: List[object] = []
        self._gpu_state = None
        self._gpu_random_u = None
        self._gpu_random_u_hw = None
        self._gpu_factor_values_flat_fix = None
        self._gpu_gumbel_lut_fix = None

        if self.use_energy and self.requested_device == 'gpu' and self.mode == 'chromatic' and cuda is not None:
            try:
                if cuda.is_available():
                    self._init_cuda_backend()
                    self._cuda_enabled = True
                    self.resolved_device = 'gpu'
            except Exception:
                self._cuda_enabled = False
                self.resolved_device = 'cpu'

        self.metadata = BackendMetadata(
            requested_device=requested_device,
            resolved_device=self.resolved_device,
            mode=self.mode,
            num_colors=len(self._color_groups),
        )

    def _init_cuda_backend(self) -> None:
        self._gpu_structures = {
            key: cuda.to_device(value)
            for key, value in self._structures.items()
        }
        self._gpu_color_groups = [cuda.to_device(group) for group in self._color_groups]
        self._gpu_outputs = [
            cuda.device_array(len(group), dtype=np.int32)
            for group in self._color_groups
        ]
        self._gpu_state = cuda.device_array(self.model.num_variables, dtype=np.int32)
        self._gpu_random_u = cuda.device_array(self.model.num_variables, dtype=np.float64)
        if self._hw_enabled:
            self._gpu_random_u_hw = cuda.device_array(
                (self.model.num_variables, int(self._structures['max_labels'])),
                dtype=np.int32,
            )
            self._gpu_factor_values_flat_fix = cuda.to_device(self._factor_values_flat_fix)
            self._gpu_gumbel_lut_fix = cuda.to_device(self._gumbel_lut_fix)

    def sample_gumbel_fix_scalar(self, rng: np.random.Generator) -> int:
        """Sample one fixed-point gumbel value using backend LUT interpolation path."""
        if not self._hw_enabled:
            raise ValueError('sample_gumbel_fix_scalar requires sampler_mode=hw')

        u = np.int32(rng.integers(1, 1 << self._gumbel_u_width, dtype=np.int32))
        g_fix = _sample_gumbel_fix_from_u(
            u,
            self._gumbel_lut_fix,
            self._gumbel_entry_count,
        )
        return int(g_fix)

    def _sweep_gpu_chromatic(self, state: np.ndarray, temperature: float, rng: np.random.Generator) -> None:
        self._gpu_state.copy_to_device(state)
        if self._hw_enabled:
            random_u_hw = rng.integers(
                1,
                1 << self._gumbel_u_width,
                size=(len(state), int(self._structures['max_labels'])),
                dtype=np.int32,
            )
            self._gpu_random_u_hw.copy_to_device(random_u_hw)
        else:
            random_u = rng.random(len(state), dtype=np.float64)
            self._gpu_random_u.copy_to_device(random_u)

        threads_per_block = 128

        for group_dev, out_dev in zip(self._gpu_color_groups, self._gpu_outputs):
            group_size = len(group_dev)
            blocks = (group_size + threads_per_block - 1) // threads_per_block

            if self._hw_enabled:
                chromatic_group_compute_cuda_hw[blocks, threads_per_block](
                    self._gpu_state,
                    group_dev,
                    self._gpu_random_u_hw,
                    temperature,
                    1 if self.max_config else 0,
                    self._gpu_structures['num_labels'],
                    self._gpu_structures['var_factor_offsets'],
                    self._gpu_structures['var_factor_indices'],
                    self._gpu_structures['factor_arities'],
                    self._gpu_structures['factor_vars'],
                    self._gpu_structures['factor_strides'],
                    self._gpu_structures['factor_offsets'],
                    self._gpu_factor_values_flat_fix,
                    self._fix_min,
                    self._fix_max,
                    self._gpu_gumbel_lut_fix,
                    self._gumbel_entry_count,
                    out_dev,
                )
            else:
                chromatic_group_compute_cuda[blocks, threads_per_block](
                    self._gpu_state,
                    group_dev,
                    self._gpu_random_u,
                    temperature,
                    1 if self.max_config else 0,
                    self._gpu_structures['num_labels'],
                    self._gpu_structures['var_factor_offsets'],
                    self._gpu_structures['var_factor_indices'],
                    self._gpu_structures['factor_arities'],
                    self._gpu_structures['factor_vars'],
                    self._gpu_structures['factor_strides'],
                    self._gpu_structures['factor_offsets'],
                    self._gpu_structures['factor_values_flat'],
                    out_dev,
                )

            apply_group_updates_cuda[blocks, threads_per_block](
                self._gpu_state,
                group_dev,
                out_dev,
            )

        cuda.synchronize()
        self._gpu_state.copy_to_host(state)

    def sweep_batched_chromatic(
        self,
        state_batched: np.ndarray,
        temperatures: np.ndarray,
        random_u_batched: Optional[np.ndarray] = None,
        random_u_hw_batched: Optional[np.ndarray] = None,
    ) -> None:
        """Run one chromatic sweep for multiple chains in one backend call (SW/HW)."""
        if self.mode != 'chromatic':
            raise ValueError('Batched chromatic sweep requires chromatic backend mode')

        chain_count = int(state_batched.shape[0])
        if chain_count <= 0:
            return

        if self._hw_enabled:
            if random_u_hw_batched is None:
                raise ValueError('random_u_hw_batched is required for batched HW chromatic sweep')
        else:
            if random_u_batched is None:
                raise ValueError('random_u_batched is required for batched SW chromatic sweep')

        if self._cuda_enabled and self.resolved_device == 'gpu':
            state_dev = cuda.to_device(np.ascontiguousarray(state_batched, dtype=np.int32))
            temp_dev = cuda.to_device(np.ascontiguousarray(temperatures, dtype=np.float64))
            if self._hw_enabled:
                rand_hw_dev = cuda.to_device(np.ascontiguousarray(random_u_hw_batched, dtype=np.int32))
            else:
                rand_dev = cuda.to_device(np.ascontiguousarray(random_u_batched, dtype=np.float64))

            threads_per_block = 128
            for group_dev in self._gpu_color_groups:
                group_size = len(group_dev)
                out_dev = cuda.device_array((chain_count, group_size), dtype=np.int32)
                total_work = chain_count * group_size
                blocks = (total_work + threads_per_block - 1) // threads_per_block

                if self._hw_enabled:
                    chromatic_group_compute_cuda_hw_batched[blocks, threads_per_block](
                        state_dev,
                        group_dev,
                        rand_hw_dev,
                        temp_dev,
                        1 if self.max_config else 0,
                        self._gpu_structures['num_labels'],
                        self._gpu_structures['var_factor_offsets'],
                        self._gpu_structures['var_factor_indices'],
                        self._gpu_structures['factor_arities'],
                        self._gpu_structures['factor_vars'],
                        self._gpu_structures['factor_strides'],
                        self._gpu_structures['factor_offsets'],
                        self._gpu_factor_values_flat_fix,
                        self._fix_min,
                        self._fix_max,
                        self._gpu_gumbel_lut_fix,
                        self._gumbel_entry_count,
                        out_dev,
                    )
                else:
                    chromatic_group_compute_cuda_batched[blocks, threads_per_block](
                        state_dev,
                        group_dev,
                        rand_dev,
                        temp_dev,
                        1 if self.max_config else 0,
                        self._gpu_structures['num_labels'],
                        self._gpu_structures['var_factor_offsets'],
                        self._gpu_structures['var_factor_indices'],
                        self._gpu_structures['factor_arities'],
                        self._gpu_structures['factor_vars'],
                        self._gpu_structures['factor_strides'],
                        self._gpu_structures['factor_offsets'],
                        self._gpu_structures['factor_values_flat'],
                        out_dev,
                    )

                apply_group_updates_cuda_batched[blocks, threads_per_block](
                    state_dev,
                    group_dev,
                    out_dev,
                )

            cuda.synchronize()
            state_dev.copy_to_host(state_batched)
            return

        # CPU chromatic batched path
        for group in self._color_groups:
            snapshot = state_batched.copy()
            if self._hw_enabled:
                new_labels = chromatic_group_compute_numba_hw_batched(
                    snapshot,
                    group,
                    random_u_hw_batched,
                    temperatures,
                    self.max_config,
                    self._structures['num_labels'],
                    self._structures['var_is_multiply'],
                    self._structures['var_factor_offsets'],
                    self._structures['var_factor_indices'],
                    self._structures['factor_arities'],
                    self._structures['factor_vars'],
                    self._structures['factor_strides'],
                    self._structures['factor_offsets'],
                    self._factor_values_flat_fix,
                    self._factor_values_flat_log_fix,
                    self._var_factor_shift_bias_fix,
                    self._fix_min,
                    self._fix_max,
                    self._gumbel_lut_fix,
                    self._gumbel_entry_count,
                )
            else:
                new_labels = chromatic_group_compute_numba_batched(
                    snapshot,
                    group,
                    random_u_batched,
                    temperatures,
                    self.max_config,
                    self.use_energy,
                    self._structures['num_labels'],
                    self._structures['var_is_multiply'],
                    self._structures['max_labels'],
                    self._structures['var_factor_offsets'],
                    self._structures['var_factor_indices'],
                    self._structures['factor_arities'],
                    self._structures['factor_vars'],
                    self._structures['factor_strides'],
                    self._structures['factor_offsets'],
                    self._structures['factor_values_flat'],
                )
            apply_group_updates_numba_batched(state_batched, group, new_labels)

    def sweep(self, state: np.ndarray, temperature: float, rng: np.random.Generator) -> None:
        if self._hw_enabled:
            if self.mode == 'sequential':
                max_labels = int(self._structures['max_labels'])
                random_u_hw = rng.integers(
                    1,
                    1 << self._gumbel_u_width,
                    size=(len(state), max_labels),
                    dtype=np.int32,
                )
                sequential_sweep_numba_hw(
                    state,
                    random_u_hw,
                    temperature,
                    self.max_config,
                    self._structures['num_labels'],
                    self._structures['var_is_multiply'],
                    self._structures['var_factor_offsets'],
                    self._structures['var_factor_indices'],
                    self._structures['factor_arities'],
                    self._structures['factor_vars'],
                    self._structures['factor_strides'],
                    self._structures['factor_offsets'],
                    self._factor_values_flat_fix,
                    self._factor_values_flat_log_fix,
                    self._var_factor_shift_bias_fix,
                    self._fix_min,
                    self._fix_max,
                    self._gumbel_lut_fix,
                    self._gumbel_entry_count,
                )
                return

            if self._cuda_enabled and self.resolved_device == 'gpu':
                self._sweep_gpu_chromatic(state, temperature, rng)
                return

            max_labels = int(self._structures['max_labels'])
            random_u_hw = rng.integers(
                1,
                1 << self._gumbel_u_width,
                size=(len(state), max_labels),
                dtype=np.int32,
            )
            for group in self._color_groups:
                snapshot = state.copy()
                new_labels = chromatic_group_compute_numba_hw(
                    snapshot,
                    group,
                    random_u_hw,
                    temperature,
                    self.max_config,
                    self._structures['num_labels'],
                    self._structures['var_is_multiply'],
                    self._structures['var_factor_offsets'],
                    self._structures['var_factor_indices'],
                    self._structures['factor_arities'],
                    self._structures['factor_vars'],
                    self._structures['factor_strides'],
                    self._structures['factor_offsets'],
                    self._factor_values_flat_fix,
                    self._factor_values_flat_log_fix,
                    self._var_factor_shift_bias_fix,
                    self._fix_min,
                    self._fix_max,
                    self._gumbel_lut_fix,
                    self._gumbel_entry_count,
                )
                for i in range(len(group)):
                    state[group[i]] = new_labels[i]
            return

        if self.mode == 'sequential':
            random_u = rng.random(len(state), dtype=np.float64)
            sequential_sweep_numba(
                state,
                random_u,
                temperature,
                self.max_config,
                self.use_energy,
                self._structures['num_labels'],
                self._structures['var_is_multiply'],
                self._structures['max_labels'],
                self._structures['var_factor_offsets'],
                self._structures['var_factor_indices'],
                self._structures['factor_arities'],
                self._structures['factor_vars'],
                self._structures['factor_strides'],
                self._structures['factor_offsets'],
                self._structures['factor_values_flat'],
            )
            return

        if not self.use_energy:
            # Probability-mode BN path: keep numba acceleration but use the
            # robust sequential update kernel to preserve exact GGIR semantics.
            random_u = rng.random(len(state), dtype=np.float64)
            sequential_sweep_numba(
                state,
                random_u,
                temperature,
                self.max_config,
                self.use_energy,
                self._structures['num_labels'],
                self._structures['var_is_multiply'],
                self._structures['max_labels'],
                self._structures['var_factor_offsets'],
                self._structures['var_factor_indices'],
                self._structures['factor_arities'],
                self._structures['factor_vars'],
                self._structures['factor_strides'],
                self._structures['factor_offsets'],
                self._structures['factor_values_flat'],
            )
            return

        if self._cuda_enabled and self.resolved_device == 'gpu':
            self._sweep_gpu_chromatic(state, temperature, rng)
            return

        random_u = rng.random(len(state), dtype=np.float64)
        for group in self._color_groups:
            snapshot = state.copy()
            new_labels = chromatic_group_compute_numba(
                snapshot,
                group,
                random_u,
                temperature,
                self.max_config,
                self.use_energy,
                self._structures['num_labels'],
                self._structures['var_is_multiply'],
                self._structures['max_labels'],
                self._structures['var_factor_offsets'],
                self._structures['var_factor_indices'],
                self._structures['factor_arities'],
                self._structures['factor_vars'],
                self._structures['factor_strides'],
                self._structures['factor_offsets'],
                self._structures['factor_values_flat'],
            )
            for i in range(len(group)):
                state[group[i]] = new_labels[i]


def create_numba_backend(
    model: GraphicalModel,
    mode: str = 'sequential',
    requested_device: str = 'cpu',
    max_config: bool = False,
    use_energy: bool = True,
    hw_prob_log_shift: float = 8.0,
    hw_shift_bias_enabled: bool = False,
    sampler_mode: str = 'sw',
    fix_signed: bool = True,
    fix_int_bits: int = 7,
    fix_frac_bits: int = 8,
    gumbel_u_width: int = 8,
    gumbel_entry_count: int = 64,
    gumbel_lut_fix: Optional[np.ndarray] = None,
) -> NumbaBackendSampler:
    return NumbaBackendSampler(
        model=model,
        mode=mode,
        requested_device=requested_device,
        max_config=max_config,
        use_energy=use_energy,
        hw_prob_log_shift=hw_prob_log_shift,
        hw_shift_bias_enabled=hw_shift_bias_enabled,
        sampler_mode=sampler_mode,
        fix_signed=fix_signed,
        fix_int_bits=fix_int_bits,
        fix_frac_bits=fix_frac_bits,
        gumbel_u_width=gumbel_u_width,
        gumbel_entry_count=gumbel_entry_count,
        gumbel_lut_fix=gumbel_lut_fix,
    )


HAVE_NUMBA_BACKEND = nb is not None


class OptimizedGibbsSampler(NumbaBackendSampler):
    """Backward-compatible alias for historical benchmark script."""

    def __init__(self, model: GraphicalModel, temperature: float = 1.0, max_config: bool = False):
        super().__init__(model=model, mode='sequential', requested_device='cpu', max_config=max_config)
        self.temperature = temperature
        self.state = np.zeros(model.num_variables, dtype=np.int32)
        self.rng = np.random.default_rng()

    def initialize_random(self, seed: Optional[int] = None):
        if seed is not None:
            self.rng = np.random.default_rng(seed)
        for i in range(len(self.state)):
            label_count = self.model.get_variable(i).num_labels
            self.state[i] = int(self.rng.integers(0, label_count))

    def initialize_uniform(self, label: int = 0):
        self.state.fill(label)

    def step(self) -> float:
        self.sweep(self.state, getattr(self, 'temperature', 1.0), self.rng)
        return self.compute_total_energy()

    def run(
        self,
        num_iterations: int,
        burn_in: int = 0,
        thin: int = 1,
        callback=None,
        collect_samples: bool = True,
    ):
        samples = [] if collect_samples else None
        energies = []
        total_iters = burn_in + num_iterations
        for iteration in range(total_iters):
            energy = self.step()
            energies.append(energy)
            if iteration >= burn_in and (iteration - burn_in) % thin == 0 and collect_samples:
                samples.append(self.state.copy())
            if callback is not None:
                callback(iteration, energy)
        if collect_samples:
            samples = np.array(samples)
        return samples, np.array(energies)

    def get_current_state(self) -> np.ndarray:
        return self.state.copy()

    def compute_total_energy(self) -> float:
        total = 0.0
        structures = self._structures
        state = self.state
        for factor_idx in range(len(structures['factor_arities'])):
            arity = structures['factor_arities'][factor_idx]
            lut_index = structures['factor_offsets'][factor_idx]
            for p in range(arity):
                var_idx = structures['factor_vars'][factor_idx, p]
                lut_index += state[var_idx] * structures['factor_strides'][factor_idx, p]
            total += structures['factor_values_flat'][lut_index]
        return total


def create_optimized_sampler(
    model: GraphicalModel,
    temperature: float = 1.0,
    max_config: bool = False,
) -> OptimizedGibbsSampler:
    sampler = OptimizedGibbsSampler(model=model, temperature=temperature, max_config=max_config)
    return sampler
