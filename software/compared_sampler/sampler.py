"""
Compared sampler implementations based on Glauber dynamics.

Independent from `gibbs_sampler.sampler`; reuses the same model parser and
temperature schedule interface.

Proposal modes
--------------
bit_flip  : pick a random bit of the current label binary encoding and flip it.
            If the result falls outside [0, num_labels-1] the proposal is
            rejected and the variable stays unchanged.
adjacent  : propose current_label +1 or -1 with equal probability.
            If the result falls outside [0, num_labels-1] the proposal is
            rejected and the variable stays unchanged.

Acceptance probability
----------------------
    P(accept) = sigmoid(sign * beta * delta_E)
where sign = -1 when max_config=0 and sign = +1 when max_config=1.
where beta = 1 / T.

One step() == one full sweep (every variable visited exactly once).

Backends
--------
cpu_sequential  : pure-Python or numba sequential sweep
cpu_chromatic   : graph-coloring groups updated in sequence; within each group
                  variables are conditionally independent so order is irrelevant
gpu_chromatic   : chromatic sweep with numba prange parallelism;
                  falls back to cpu_chromatic if numba unavailable
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Dict, List, Optional

import numpy as np

from gibbs_sampler.model import CombineOp, Factor, FactorType, GraphicalModel
from gibbs_sampler.temperature_schedule import ConstantTemperature, TemperatureSchedule

# ---------------------------------------------------------------------------
# Optional numba import – reuse _build_numba_structures + energy kernel
# ---------------------------------------------------------------------------

try:
    import numba as _nb
except ImportError:
    _nb = None

try:
    from gibbs_sampler.optimized_sampler import (
        _build_numba_structures,
        HAVE_NUMBA_BACKEND as _HAVE_NUMBA_BACKEND,
    )
    if _nb is not None:
        from gibbs_sampler.optimized_sampler import _conditional_energy_for_label  # noqa: F401
    else:
        _conditional_energy_for_label = None
    _HAVE_STRUCTURES = True
except Exception:
    _build_numba_structures = None
    _conditional_energy_for_label = None
    _HAVE_NUMBA_BACKEND = False
    _HAVE_STRUCTURES = False

HAVE_NUMBA_BACKEND: bool = _nb is not None and _HAVE_STRUCTURES

# ---------------------------------------------------------------------------
# Numba kernels for Glauber dynamics
# ---------------------------------------------------------------------------

if _nb is not None and _conditional_energy_for_label is not None:

    @_nb.njit(cache=True)
    def _bit_count_nb(n):
        if n <= 1:
            return 1
        val = n - 1
        count = 0
        while val > 0:
            count += 1
            val >>= 1
        return count

    @_nb.njit(cache=True)
    def _glauber_accept_prob_nb(delta_e, temperature, max_config):
        beta = 1.0 / max(temperature, 1e-12)
        arg = beta * delta_e if max_config else -beta * delta_e
        if arg >= 0.0:
            return 1.0 / (1.0 + np.exp(-arg))
        exp_arg = np.exp(arg)
        return exp_arg / (1.0 + exp_arg)

    @_nb.njit(cache=True)
    def _glauber_seq_bit_flip_nb(
        state, random_u, random_prop, temperature, max_config, num_labels,
        var_factor_offsets, var_factor_indices,
        factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
    ):
        for var_idx in range(len(state)):
            label_count = num_labels[var_idx]
            if label_count <= 1:
                continue
            current_label = state[var_idx]
            bc = _bit_count_nb(label_count)
            bit_idx = int(random_prop[var_idx] * bc)
            if bit_idx >= bc:
                bit_idx = bc - 1
            proposed = current_label ^ (1 << bit_idx)
            if proposed < 0 or proposed >= label_count:
                continue
            e_cur = _conditional_energy_for_label(
                var_idx, current_label, state,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            e_prop = _conditional_energy_for_label(
                var_idx, proposed, state,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            if random_u[var_idx] < _glauber_accept_prob_nb(e_prop - e_cur, temperature, max_config):
                state[var_idx] = proposed

    @_nb.njit(cache=True)
    def _glauber_seq_adjacent_nb(
        state, random_u, random_prop, temperature, max_config, num_labels,
        var_factor_offsets, var_factor_indices,
        factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
    ):
        for var_idx in range(len(state)):
            label_count = num_labels[var_idx]
            if label_count <= 1:
                continue
            current_label = state[var_idx]
            direction = -1 if random_prop[var_idx] < 0.5 else 1
            proposed = current_label + direction
            if proposed < 0 or proposed >= label_count:
                continue
            e_cur = _conditional_energy_for_label(
                var_idx, current_label, state,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            e_prop = _conditional_energy_for_label(
                var_idx, proposed, state,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            if random_u[var_idx] < _glauber_accept_prob_nb(e_prop - e_cur, temperature, max_config):
                state[var_idx] = proposed

    @_nb.njit(parallel=True, cache=True)
    def _glauber_chr_bit_flip_nb(
        state_snapshot, state_out, group_vars,
        random_u, random_prop, temperature, max_config, num_labels,
        var_factor_offsets, var_factor_indices,
        factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
    ):
        for i in _nb.prange(len(group_vars)):
            var_idx = group_vars[i]
            label_count = num_labels[var_idx]
            if label_count <= 1:
                state_out[i] = state_snapshot[var_idx]
                continue
            current_label = state_snapshot[var_idx]
            bc = _bit_count_nb(label_count)
            bit_idx = int(random_prop[var_idx] * bc)
            if bit_idx >= bc:
                bit_idx = bc - 1
            proposed = current_label ^ (1 << bit_idx)
            if proposed < 0 or proposed >= label_count:
                state_out[i] = current_label
                continue
            e_cur = _conditional_energy_for_label(
                var_idx, current_label, state_snapshot,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            e_prop = _conditional_energy_for_label(
                var_idx, proposed, state_snapshot,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            if random_u[var_idx] < _glauber_accept_prob_nb(e_prop - e_cur, temperature, max_config):
                state_out[i] = proposed
            else:
                state_out[i] = current_label

    @_nb.njit(parallel=True, cache=True)
    def _glauber_chr_adjacent_nb(
        state_snapshot, state_out, group_vars,
        random_u, random_prop, temperature, max_config, num_labels,
        var_factor_offsets, var_factor_indices,
        factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
    ):
        for i in _nb.prange(len(group_vars)):
            var_idx = group_vars[i]
            label_count = num_labels[var_idx]
            if label_count <= 1:
                state_out[i] = state_snapshot[var_idx]
                continue
            current_label = state_snapshot[var_idx]
            direction = -1 if random_prop[var_idx] < 0.5 else 1
            proposed = current_label + direction
            if proposed < 0 or proposed >= label_count:
                state_out[i] = current_label
                continue
            e_cur = _conditional_energy_for_label(
                var_idx, current_label, state_snapshot,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            e_prop = _conditional_energy_for_label(
                var_idx, proposed, state_snapshot,
                var_factor_offsets, var_factor_indices,
                factor_arities, factor_vars, factor_strides, factor_offsets, factor_values_flat,
            )
            if random_u[var_idx] < _glauber_accept_prob_nb(e_prop - e_cur, temperature, max_config):
                state_out[i] = proposed
            else:
                state_out[i] = current_label

else:
    _glauber_seq_bit_flip_nb = None
    _glauber_seq_adjacent_nb = None
    _glauber_chr_bit_flip_nb = None
    _glauber_chr_adjacent_nb = None


# ---------------------------------------------------------------------------
# Numba backend wrapper
# ---------------------------------------------------------------------------

class GlauberNumbaBackend:
    """
    Numba-accelerated sweep backend for GlauberSampler.
    Supports sequential and chromatic modes for bit_flip and adjacent proposals.
    gpu device uses numba prange (cpu cores), same semantics as cpu_chromatic.
    """

    def __init__(
        self,
        model: GraphicalModel,
        proposal: str,
        mode: str,
        requested_device: str = 'cpu',
        max_config: bool = False,
    ):
        if not HAVE_NUMBA_BACKEND:
            raise ImportError('numba is required for GlauberNumbaBackend')
        if proposal not in ('bit_flip', 'adjacent'):
            raise ValueError(f'Unsupported proposal for numba backend: {proposal}')
        if mode not in ('sequential', 'chromatic'):
            raise ValueError(f'Unsupported mode: {mode}')

        self.proposal = proposal
        self.mode = mode
        self.requested_device = requested_device
        self.max_config = bool(max_config)
        self.resolved_device = 'cpu'

        self._structures = _build_numba_structures(model)
        self._color_groups: List[np.ndarray] = [
            np.array(g, dtype=np.int32) for g in model.get_color_groups() if g
        ]
        self.num_colors = len(self._color_groups)

    def sweep(self, state: np.ndarray, temperature: float, rng) -> None:
        s = self._structures
        n = len(state)
        random_u = rng.random(n, dtype=np.float64)
        random_prop = rng.random(n, dtype=np.float64)

        kwargs = (
            s['num_labels'],
            s['var_factor_offsets'], s['var_factor_indices'],
            s['factor_arities'], s['factor_vars'], s['factor_strides'],
            s['factor_offsets'], s['factor_values_flat'],
        )

        if self.mode == 'sequential':
            fn = _glauber_seq_bit_flip_nb if self.proposal == 'bit_flip' else _glauber_seq_adjacent_nb
            fn(state, random_u, random_prop, temperature, self.max_config, *kwargs)
        else:
            chr_fn = _glauber_chr_bit_flip_nb if self.proposal == 'bit_flip' else _glauber_chr_adjacent_nb
            for group in self._color_groups:
                snapshot = state.copy()
                state_out = np.empty(len(group), dtype=np.int32)
                chr_fn(snapshot, state_out, group, random_u, random_prop, temperature, self.max_config, *kwargs)
                for i in range(len(group)):
                    state[group[i]] = state_out[i]


# ---------------------------------------------------------------------------
# Factor function classes (independent copy; mirrors gibbs_sampler.sampler)
# ---------------------------------------------------------------------------

class FactorFunction:
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        raise NotImplementedError


class PottsFactor(FactorFunction):
    def __init__(self, weight: float, use_energy: bool = True):
        self.weight = weight
        self.use_energy = use_energy

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != 2:
            raise ValueError("Pairwise Potts factor requires exactly 2 labels")
        return 0.0 if labels[0] == labels[1] else self.weight


class LinFactor(FactorFunction):
    def __init__(self, use_energy: bool = True):
        self.use_energy = use_energy

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != 2:
            raise ValueError("Pairwise Lin factor requires exactly 2 labels")
        return float(abs(labels[0] - labels[1]))


class QuadFactor(FactorFunction):
    def __init__(self, use_energy: bool = True):
        self.use_energy = use_energy

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != 2:
            raise ValueError("Pairwise Quad factor requires exactly 2 labels")
        diff = labels[0] - labels[1]
        return float(diff * diff)


class UniformFactor(FactorFunction):
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        return 1.0


class AssignDataFactor(FactorFunction):
    def __init__(self, factor_param: Optional[str]):
        if not factor_param:
            raise ValueError("Assign data factor requires non-empty factor_param")
        param = factor_param.strip()
        match = re.match(r'-?D\((\d+)\)\s*(.*)', param)
        if not match:
            raise ValueError(f"Invalid Assign factor_param: {factor_param}")
        self.lut_depth = int(match.group(1))
        self.lut_values = [float(t) for t in match.group(2).split()]

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        model: Optional[GraphicalModel] = kwargs.get('model')
        factor: Optional[Factor] = kwargs.get('factor')
        if model is None or factor is None:
            raise ValueError("AssignDataFactor requires model and factor context")
        bases = [model.get_variable(idx).num_labels for idx in factor.variables]
        expected = 1
        for b in bases:
            expected *= b
        if len(self.lut_values) != expected:
            raise ValueError(f"Assign LUT size mismatch: expected {expected}, got {len(self.lut_values)}")
        lut_index = 0
        for label, base in zip(labels, bases):
            label_int = int(label)
            if label_int < 0 or label_int >= base:
                raise ValueError(f"Label {label_int} out of range for base {base}")
            lut_index = lut_index * base + label_int
        return self.lut_values[lut_index]


class QuboQFactor(FactorFunction):
    def __init__(self, factor_param: Optional[str], use_energy: bool = True):
        self.use_energy = use_energy
        if not factor_param:
            raise ValueError("QUBO.Q factor requires non-empty factor_param")
        param = factor_param.strip()
        match = re.match(r'QUBO\.Q\(([^)]*)\)', param)
        weight_str = match.group(1).strip() if match else param
        self.weight = float(weight_str)

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != 2:
            raise ValueError("QUBO.Q factor requires exactly 2 labels")
        return self.weight * float(labels[0]) * float(labels[1])


class MFCBiasFactor(FactorFunction):
    def __init__(self, factor_param: Optional[str]):
        if not factor_param:
            raise ValueError("MFC factor requires non-empty factor_param")
        param = factor_param.strip()
        if param.startswith('MFC'):
            param = param[3:].strip()
        match = re.match(r'-?D\((\d+)\)\s*(.*)', param)
        if not match:
            raise ValueError(f"Invalid MFC factor_param: {factor_param}")
        self.num_labels = int(match.group(1))
        token_part = match.group(2).strip()
        tokens = token_part.split() if token_part else []
        if len(tokens) == self.num_labels:
            mapped, ok = [], True
            for t in tokens:
                m = re.search(r'(\d+)$', t)
                if m is None:
                    ok = False
                    break
                mapped.append(int(m.group(1)))
            self.label_to_bias_index = mapped if ok else list(range(self.num_labels))
        else:
            self.label_to_bias_index = list(range(self.num_labels))
        self.required_bias_size = (
            max(self.label_to_bias_index) + 1 if self.label_to_bias_index else self.num_labels
        )

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != 1:
            raise ValueError("MFC factor requires exactly one variable")
        bias_vec = kwargs.get('mfc_bias')
        lambda_coeff = float(kwargs.get('mfc_lambda', 1.0))
        if bias_vec is None:
            return 0.0
        label = int(labels[0])
        if label < 0 or label >= len(self.label_to_bias_index):
            return 0.0
        bias_idx = self.label_to_bias_index[label]
        if bias_idx < 0 or bias_idx >= len(bias_vec):
            return 0.0
        return lambda_coeff * float(bias_vec[bias_idx])


# ---------------------------------------------------------------------------
# Main sampler
# ---------------------------------------------------------------------------

class GlauberSampler:
    """
    Glauber-dynamics sampler with a Gibbs-compatible API.

    Parameters
    ----------
    model               : GraphicalModel
    temperature         : initial temperature
    use_energy          : True → energy-based (ADD combine op)
    log_file            : optional debug log path
    temperature_schedule: TemperatureSchedule (default: ConstantTemperature)
    proposal            : 'bit_flip' | 'adjacent'
    backend_mode        : 'sequential' | 'chromatic'
    backend_device      : 'cpu' | 'gpu'
                          ('gpu' currently uses cpu+numba prange)
    mfc_params          : MFC hyperparameter dict {'alpha', 'lambda', 'f'}
    """

    def __init__(
        self,
        model: GraphicalModel,
        temperature: float = 1.0,
        use_energy: bool = True,
        max_config: bool = False,
        log_file: Optional[str] = None,
        temperature_schedule: Optional[TemperatureSchedule] = None,
        proposal: str = 'bit_flip',
        backend_mode: str = 'sequential',
        backend_device: str = 'cpu',
        mfc_params: Optional[dict] = None,
    ):
        self.model = model
        self.temperature = temperature
        self.use_energy = use_energy
        self.max_config = bool(max_config)
        self.log_file = log_file
        self.temperature_schedule = temperature_schedule or ConstantTemperature(temperature)
        self.current_iteration = 0
        self.proposal = self._normalize_proposal(proposal)
        self.backend_mode = self._normalize_mode(backend_mode)
        self.backend_device_requested = self._normalize_device(backend_device)
        self.backend_device_resolved = 'cpu'
        self._rng = np.random.default_rng()
        self.mfc_params = dict(mfc_params or {})

        # MFC runtime state
        self._mfc_factor_vars: set = set()
        self._mfc_required_bias_size = 0
        self._mfc_enabled = False
        self._mfc_alpha = 1.0
        self._mfc_lambda = 0.0
        self._mfc_update_every = 1
        self._mfc_sweep_counter = 0
        self._mfc_iir_bins = np.array([], dtype=np.float64)
        self._mfc_bias = np.array([], dtype=np.float64)

        if log_file:
            logging.basicConfig(
                level=logging.DEBUG,
                format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                handlers=[logging.FileHandler(log_file, mode='a')],
            )
        self.logger = logging.getLogger(__name__)

        self.state = np.zeros(model.num_variables, dtype=np.int32)
        self.energy_trajectory: list = []
        self.sweep_energy_trajectory: list = []
        self.trajectory = self.sweep_energy_trajectory
        self.trajactory = self.sweep_energy_trajectory

        self.factor_functions: Dict[str, Callable] = {}
        self._factor_instances: Dict[int, FactorFunction] = {}
        self._register_default_factors()
        self._build_factor_instances()

        self._numba_backend: Optional[GlauberNumbaBackend] = None
        self._color_groups: Optional[List] = None
        self._init_backend()

    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_proposal(p: str) -> str:
        n = str(p).strip().lower().replace('-', '_')
        aliases = {
            'bit': 'bit_flip', 'bitflip': 'bit_flip', 'bit_flip': 'bit_flip',
            'adjacent': 'adjacent', 'neighbor': 'adjacent', 'adjacent_label': 'adjacent',
        }
        if n not in aliases:
            raise ValueError(f"Unsupported proposal mode: {p}")
        return aliases[n]

    @staticmethod
    def _normalize_mode(m: str) -> str:
        v = str(m).strip().lower()
        if v not in ('sequential', 'chromatic'):
            raise ValueError(f"Unsupported backend mode: {m}")
        return v

    @staticmethod
    def _normalize_device(d: str) -> str:
        v = str(d).strip().lower()
        if v not in ('cpu', 'gpu'):
            raise ValueError(f"Unsupported backend device: {d}")
        return v

    def _init_backend(self):
        """Initialise numba sweep backend, respecting MFC constraint."""
        # MFC dynamic bias cannot run inside numba kernels.
        if self._mfc_enabled:
            self._numba_backend = None
            self.backend_device_resolved = 'cpu'
            self.backend_mode = 'sequential'
            return

        self.backend_device_resolved = 'cpu'

        if not HAVE_NUMBA_BACKEND:
            if self.backend_mode == 'chromatic':
                raise RuntimeError(
                    "Chromatic backend requires numba. "
                    "Install numba or use backend_mode='sequential'."
                )
            self._numba_backend = None
            return

        self._numba_backend = GlauberNumbaBackend(
            model=self.model,
            proposal=self.proposal,
            mode=self.backend_mode,
            requested_device=self.backend_device_requested,
            max_config=self.max_config,
        )
        if self.backend_mode == 'chromatic':
            self._color_groups = self.model.get_color_groups()

    # ------------------------------------------------------------------
    # Factor helpers
    # ------------------------------------------------------------------

    def _register_default_factors(self):
        self.register_factor('Potts', lambda w: PottsFactor(float(w), use_energy=self.use_energy))
        self.register_factor('Lin', lambda param: LinFactor(use_energy=self.use_energy))
        self.register_factor('Quad', lambda param: QuadFactor(use_energy=self.use_energy))
        self.register_factor('Data', self._create_data_factor)
        self.register_factor('QUBO.Q', lambda spec: QuboQFactor(spec, use_energy=self.use_energy))
        self.register_factor('MFC', self._create_mfc_factor)

    def _create_data_factor(self, factor_param):
        if factor_param and re.match(r'-?D\(\d+\)', factor_param.strip()):
            return AssignDataFactor(factor_param)
        return UniformFactor()

    def _create_mfc_factor(self, factor_param):
        return MFCBiasFactor(factor_param)

    def _get_factor_registry_name(self, factor: Factor) -> str:
        if factor.factor_type != FactorType.CUSTOM:
            return factor.factor_type.value
        if factor.factor_param:
            m = re.match(r'([\w\.]+)(?:\(|\s|$)', factor.factor_param.strip())
            if m:
                return m.group(1)
        return FactorType.CUSTOM.value

    def _build_factor_instances(self):
        self._factor_instances.clear()
        self._mfc_factor_vars.clear()
        self._mfc_required_bias_size = 0

        def _reg_mfc(factor: Factor, ff: FactorFunction):
            if not isinstance(ff, MFCBiasFactor):
                return
            if factor.variables:
                self._mfc_factor_vars.add(int(factor.variables[0]))
            self._mfc_required_bias_size = max(self._mfc_required_bias_size, ff.required_bias_size)

        for var in self.model.variables:
            for factor in var.factors:
                key = self._get_factor_registry_name(factor)
                factory = self.factor_functions.get(key)
                if factory is None:
                    raise ValueError(f"Unregistered factor type: {key}, vars={factor.variables}")
                ff = factory(factor.factor_param)
                self._factor_instances[id(factor)] = ff
                _reg_mfc(factor, ff)

        for factor in self.model.get_global_factors():
            if id(factor) in self._factor_instances:
                continue
            key = self._get_factor_registry_name(factor)
            factory = self.factor_functions.get(key)
            if factory is None:
                raise ValueError(f"Unregistered factor type: {key}, vars={factor.variables}")
            ff = factory(factor.factor_param)
            self._factor_instances[id(factor)] = ff
            _reg_mfc(factor, ff)

        self._setup_mfc_runtime()

    def _setup_mfc_runtime(self):
        if not self._mfc_factor_vars:
            self._mfc_enabled = False
            return
        self._mfc_enabled = True
        self._mfc_alpha = float(self.mfc_params.get('alpha', 1.0))
        self._mfc_lambda = float(self.mfc_params.get('lambda', 0.0))
        self._mfc_update_every = max(1, int(self.mfc_params.get('f', 1)))
        self._mfc_sweep_counter = 0
        self._mfc_iir_bins = np.zeros(self._mfc_required_bias_size, dtype=np.float64)
        self._mfc_bias = np.zeros(self._mfc_required_bias_size, dtype=np.float64)

    def _compute_mfc_bins(self):
        if not self._mfc_factor_vars:
            return np.zeros(self._mfc_required_bias_size, dtype=np.float64)
        idxs = np.array(sorted(self._mfc_factor_vars), dtype=np.int32)
        labels = self.state[idxs]
        return np.bincount(labels, minlength=self._mfc_required_bias_size).astype(np.float64)

    def _initialize_mfc_bias(self):
        if not self._mfc_enabled:
            return
        self._mfc_iir_bins = self._compute_mfc_bins()
        self._mfc_bias = 2.0 * self._mfc_iir_bins
        self._mfc_sweep_counter = 0

    def _update_mfc_bias_if_needed(self):
        if not self._mfc_enabled:
            return
        self._mfc_sweep_counter += 1
        if self._mfc_sweep_counter < self._mfc_update_every:
            return
        self._mfc_sweep_counter = 0
        bins = self._compute_mfc_bins()
        self._mfc_iir_bins = self._mfc_alpha * bins + (1.0 - self._mfc_alpha) * self._mfc_iir_bins
        self._mfc_bias = 2.0 * self._mfc_iir_bins

    def register_factor(self, factor_type: str, factory: Callable):
        self.factor_functions[factor_type] = factory

    # ------------------------------------------------------------------
    # State init
    # ------------------------------------------------------------------

    def initialize_random(self, seed: Optional[int] = None):
        if seed is not None:
            self._rng = np.random.default_rng(seed)
            np.random.seed(seed)
        for i, var in enumerate(self.model.variables):
            self.state[i] = int(self._rng.integers(0, var.num_labels))
        self._initialize_mfc_bias()

    def initialize_state(self, state_values):
        if len(state_values) != self.model.num_variables:
            raise ValueError(
                f"Initial state length mismatch: expected {self.model.num_variables}, got {len(state_values)}"
            )
        for i, (value, var) in enumerate(zip(state_values, self.model.variables)):
            label = int(value)
            if label < 0 or label >= var.num_labels:
                raise ValueError(
                    f"Initial state label out of range at index {i}: label={label}, num_labels={var.num_labels}"
                )
            self.state[i] = label
        self._initialize_mfc_bias()

    def initialize_uniform(self, label: int = 0):
        self.state.fill(label)
        for i, var in enumerate(self.model.variables):
            if self.state[i] >= var.num_labels:
                self.state[i] = 0
        self._initialize_mfc_bias()

    # ------------------------------------------------------------------
    # Pure-Python evaluation (fallback path)
    # ------------------------------------------------------------------

    def _evaluate_factor(self, factor: Factor) -> float:
        labels = np.array([self.state[vi] for vi in factor.variables])
        ff = self._factor_instances.get(id(factor))
        if ff is None:
            raise ValueError(f"Factor instance missing: {self._get_factor_registry_name(factor)}")
        return ff.evaluate(
            labels,
            model=self.model,
            factor=factor,
            mfc_bias=self._mfc_bias if self._mfc_enabled else None,
            mfc_lambda=self._mfc_lambda,
        )

    def _compute_local_measure(self, var_index: int, label: int) -> float:
        var = self.model.get_variable(var_index)
        if var is None:
            return 0.0
        old = self.state[var_index]
        self.state[var_index] = int(label)
        measure = 0.0
        for factor in var.factors:
            fv = self._evaluate_factor(factor)
            if var.combine_op == CombineOp.ADD:
                measure += fv
            else:
                measure = (measure + fv) if self.use_energy else (measure * fv)
        self.state[var_index] = old
        if self.use_energy:
            return float(measure)
        return float(-np.log(max(float(measure), 1e-300)))

    def compute_conditional_energy(self, var_index: int, label: int) -> float:
        """Gibbs-compatible alias."""
        return self._compute_local_measure(var_index, label)

    def _compute_delta_energy(self, var_index: int, proposed: int) -> float:
        return (self._compute_local_measure(var_index, proposed) -
                self._compute_local_measure(var_index, int(self.state[var_index])))

    # ------------------------------------------------------------------
    # Proposal (pure Python)
    # ------------------------------------------------------------------

    def _propose_label(self, var_index: int) -> Optional[int]:
        var = self.model.get_variable(var_index)
        if var is None or var.num_labels <= 1:
            return None
        current = int(self.state[var_index])

        if self.proposal == 'bit_flip':
            bit_count = max(1, int(np.ceil(np.log2(var.num_labels)))) if var.num_labels > 1 else 1
            bit_index = int(self._rng.integers(0, bit_count))
            proposed = current ^ (1 << bit_index)
        else:
            direction = -1 if self._rng.random() < 0.5 else 1
            proposed = current + direction

        if proposed < 0 or proposed >= var.num_labels:
            return None
        return int(proposed)

    @staticmethod
    def _sigmoid(x: float) -> float:
        if x >= 0.0:
            exp_neg = np.exp(-x)
            return float(1.0 / (1.0 + exp_neg))
        exp_pos = np.exp(x)
        return float(exp_pos / (1.0 + exp_pos))

    def sample_variable(self, var_index: int) -> int:
        proposed = self._propose_label(var_index)
        if proposed is None:
            return int(self.state[var_index])
        delta_e = self._compute_delta_energy(var_index, proposed)
        beta = 1.0 / max(float(self.temperature), 1e-12)
        accept_logit = beta * delta_e if self.max_config else -beta * delta_e
        if self._rng.random() < self._sigmoid(accept_logit):
            self.state[var_index] = int(proposed)
        return int(self.state[var_index])

    # ------------------------------------------------------------------
    # Sweep dispatch
    # ------------------------------------------------------------------

    def step(self):
        """One full sweep: every variable visited exactly once."""
        if self._numba_backend is not None:
            self._numba_backend.sweep(self.state, self.temperature, self._rng)
            return
        if self.backend_mode == 'chromatic':
            if self._color_groups is None:
                self._color_groups = self.model.get_color_groups()
            for group in self._color_groups:
                for vi in group:
                    self.sample_variable(vi)
        else:
            for vi in range(self.model.num_variables):
                self.sample_variable(vi)

    # ------------------------------------------------------------------
    # Run loop
    # ------------------------------------------------------------------

    def run(
        self,
        num_iterations: int,
        burn_in: int = 0,
        thin: int = 1,
        callback: Optional[Callable] = None,
    ) -> np.ndarray:
        samples = []
        for iteration in range(burn_in + num_iterations):
            self.temperature = self.temperature_schedule.get_temperature(iteration)
            self.current_iteration = iteration
            self.step()
            self._update_mfc_bias_if_needed()
            current_energy = self.compute_total_energy()
            self.sweep_energy_trajectory.append(current_energy)
            if iteration >= burn_in and (iteration - burn_in) % thin == 0:
                samples.append(self.state.copy())
                self.energy_trajectory.append(current_energy)
            if callback is not None:
                callback(iteration, self.state, self)
        return np.array(samples)

    # ------------------------------------------------------------------
    # Accessors
    # ------------------------------------------------------------------

    def get_current_state(self) -> np.ndarray:
        return self.state.copy()

    def compute_total_energy(self) -> float:
        return float(sum(self._evaluate_factor(f) for f in self.model.get_global_factors()))

    def get_backend_info(self) -> Dict[str, object]:
        info: Dict[str, object] = {
            'sampler': 'glauber',
            'proposal': self.proposal,
            'mode': self.backend_mode,
            'requested_device': self.backend_device_requested,
            'resolved_device': self.backend_device_resolved,
            'numba_enabled': self._numba_backend is not None,
            'mfc_enabled': self._mfc_enabled,
            'max_config': self.max_config,
        }
        if self._numba_backend is not None:
            info['num_colors'] = self._numba_backend.num_colors
        elif self.backend_mode == 'chromatic':
            info['num_colors'] = len(self.model.get_color_groups())
        else:
            info['num_colors'] = 0
        return info


# ---------------------------------------------------------------------------
# Convenience subclasses & alias
# ---------------------------------------------------------------------------

class BitFlipGlauberSampler(GlauberSampler):
    def __init__(self, *args, **kwargs):
        kwargs['proposal'] = 'bit_flip'
        super().__init__(*args, **kwargs)


class AdjacentLabelGlauberSampler(GlauberSampler):
    def __init__(self, *args, **kwargs):
        kwargs['proposal'] = 'adjacent'
        super().__init__(*args, **kwargs)


ComparedSampler = GlauberSampler
