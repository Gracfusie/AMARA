"""
Gibbs Sampler implementation for graphical models
(1) the factor, MFC, energy evaluation is duplicated in optimized_sampler, which should be kept consistent for correctness.
(2) the hw behaviour (fixpoint+gumbel lut) support numba backend, but only use cpu-seq (should support chromatic if more powerful testing is needed).
(3) float_param of GibbsSampler decides _float_dtype. and not influence optimized_sampler.

hw quantization details: evaluate factor in float, and become fix in the accumulation.
"""

import logging
import os
import re
import numpy as np
from typing import Optional, Callable, Dict, Any
from .model import GraphicalModel, Variable, Factor, CombineOp, FactorType
from .temperature_schedule import TemperatureSchedule, ConstantTemperature

try:
    from .optimized_sampler import create_numba_backend, HAVE_NUMBA_BACKEND
except ImportError:
    create_numba_backend = None
    HAVE_NUMBA_BACKEND = False


class FactorFunction:
    """
    Base class for factor functions
    Subclass this to implement custom factor functions
    """
    
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        """
        Evaluate the factor function
        
        Args:
            labels: Array of label assignments for variables in this factor
            **kwargs: Additional parameters
            
        Returns:
            Factor value (probability or energy)
        """
        raise NotImplementedError


class PottsFactor(FactorFunction):
    """
    Potts model pairwise factor
    Energy: 0 if labels equal, weight otherwise (for Ising/Potts)
    Or: weight * (1 if equal, 0 otherwise) for probability
    """
    
    def __init__(self, weight: float, use_energy: bool = True):
        self.weight = weight
        self.use_energy = use_energy
    
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        """labels: [label_i, label_j]"""
        if len(labels) != 2:
            raise ValueError("Pairwise Potts factor requires exactly 2 labels")
        
        if self.use_energy:
            # Energy formulation: lower energy when labels agree
            # return 0.0 if labels[0] != labels[1] else self.weight
            return 0.0 if labels[0] == labels[1] else self.weight
        else:
            # Potts Factor does not support probability directly
            return 0.0

        # Pay Attention: The standard Ising / Potts Model generate lower energy for agreeing labels. There we set the model to be zero when labels are different. So weight should be negative to encourage agreement.


class LinFactor(FactorFunction):
    """
    Linear pairwise factor: absolute difference between two labels
    Energy: |label_i - label_j|
    """
    
    def __init__(self, use_energy: bool = True):
        self.use_energy = use_energy
    
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        """labels: [label_i, label_j]"""
        if len(labels) != 2:
            raise ValueError("Pairwise Lin factor requires exactly 2 labels")
        
        # Energy is the absolute difference between labels
        return float(abs(labels[0] - labels[1]))


class QuadFactor(FactorFunction):
    """
    Quadratic pairwise factor: squared difference between two labels
    Energy: (label_i - label_j)^2
    """
    
    def __init__(self, use_energy: bool = True):
        self.use_energy = use_energy
    
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        """labels: [label_i, label_j]"""
        if len(labels) != 2:
            raise ValueError("Pairwise Quad factor requires exactly 2 labels")
        
        # Energy is the squared difference between labels
        diff = labels[0] - labels[1]
        return float(diff * diff)


class UniformFactor(FactorFunction):
    """Uniform unary factor (no preference)"""
    
    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        return 1.0  # or 0.0 for energy


class AssignDataFactor(FactorFunction):
    """LUT-based data factor parsed from Assign/-D(...) payload."""

    def __init__(self, factor_param: Optional[str]):
        if not factor_param:
            raise ValueError("Assign data factor requires non-empty factor_param")

        param = factor_param.strip()
        match = re.match(r'-?D\((\d+)\)\s*(.*)', param)
        if not match:
            raise ValueError(f"Invalid Assign factor_param format: {factor_param}")

        self.lut_depth = int(match.group(1))
        data_tokens = match.group(2).split()
        self.lut_values = [float(token) for token in data_tokens]

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        model: Optional[GraphicalModel] = kwargs.get('model')
        factor: Optional[Factor] = kwargs.get('factor')
        if model is None or factor is None:
            raise ValueError("AssignDataFactor evaluation requires model and factor context")

        bases = []
        for var_idx in factor.variables:
            var = model.get_variable(var_idx)
            if var is None:
                raise ValueError(f"Variable {var_idx} not found in model")
            bases.append(var.num_labels)

        expected_entries = 1
        for base in bases:
            expected_entries *= base

        if len(self.lut_values) != expected_entries:
            raise ValueError(
                f"Assign LUT size mismatch: expected {expected_entries}, got {len(self.lut_values)}"
            )

        # Mixed-radix indexing in GGIR token order.
        # Flattened tensor shape is (last_v_size, ..., first_v_size),
        # so the first variable in factor.variables is the fastest-changing axis.
        lut_index = 0
        stride = 1
        for label, base in zip(labels, bases):
            label_int = int(label)
            if label_int < 0 or label_int >= base:
                raise ValueError(
                    f"Label {label_int} out of range for base {base} in Assign factor"
                )
            lut_index += label_int * stride
            stride *= base

        return self.lut_values[lut_index]


class QuboQFactor(FactorFunction):
    """Pairwise QUBO term: E = J * x_i * x_j for binary labels x in {0,1}."""

    def __init__(self, factor_param: Optional[str], use_energy: bool = True):
        self.use_energy = use_energy
        if not factor_param:
            raise ValueError("QUBO.Q factor requires non-empty factor_param")

        param = factor_param.strip()
        match = re.match(r'QUBO\.Q\(([^)]*)\)', param)
        if match:
            weight_str = match.group(1).strip()
        else:
            weight_str = param

        self.weight = float(weight_str)

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != 2:
            raise ValueError("QUBO.Q factor requires exactly 2 labels")

        xi = float(labels[0])
        xj = float(labels[1])
        value = self.weight * xi * xj

        if self.use_energy:
            return value

        # Probability mode is not used for current QUBO workflow; keep neutral behavior.
        return value


class CNFFactor(FactorFunction):
    """CNF clause factor: high energy only at the unique unsatisfied assignment."""

    def __init__(self, factor_param: Optional[str], use_energy: bool = True):
        self.use_energy = use_energy
        if not factor_param:
            raise ValueError("CNF factor requires non-empty factor_param")

        param = factor_param.strip()
        match = re.match(r'CNF\(([01]+)\)', param)
        if not match:
            raise ValueError(f"Invalid CNF factor_param format: {factor_param}")

        self.unsat_bits = [int(ch) for ch in match.group(1)]

    def evaluate(self, labels: np.ndarray, **kwargs) -> float:
        if len(labels) != len(self.unsat_bits):
            raise ValueError(
                f"CNF factor arity mismatch: expected {len(self.unsat_bits)}, got {len(labels)}"
            )

        for idx, label in enumerate(labels):
            label_int = int(label)
            if label_int not in (0, 1):
                raise ValueError(f"CNF factor requires binary labels, got {label_int}")
            if label_int != self.unsat_bits[idx]:
                return 0.0

        # The exact unsatisfied assignment incurs unit penalty.
        return 1.0


class MFCBiasFactor(FactorFunction):
    """Dynamic unary MFC factor: value is looked up from runtime-updated bias vector."""

    def __init__(self, factor_param: Optional[str]):
        if not factor_param:
            raise ValueError("MFC factor requires non-empty factor_param")

        param = factor_param.strip()
        if param.startswith('MFC'):
            param = param[3:].strip()

        match = re.match(r'-?D\((\d+)\)\s*(.*)', param)
        if not match:
            raise ValueError(f"Invalid MFC factor_param format: {factor_param}")

        self.num_labels = int(match.group(1))
        token_part = match.group(2).strip()
        tokens = token_part.split() if token_part else []

        if len(tokens) == self.num_labels:
            mapped_indices = []
            parse_ok = True
            for idx, token in enumerate(tokens):
                token_match = re.search(r'(\d+)$', token)
                if token_match is None:
                    parse_ok = False
                    break
                mapped_indices.append(int(token_match.group(1)))
            self.label_to_bias_index = mapped_indices if parse_ok else list(range(self.num_labels))
        else:
            self.label_to_bias_index = list(range(self.num_labels))

        self.required_bias_size = (max(self.label_to_bias_index) + 1) if self.label_to_bias_index else self.num_labels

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


class GibbsSampler:
    """
    Gibbs sampling for graphical models
    
    Supports both energy-based (Boltzmann) and probability-based sampling
    """
    
    def __init__(self, 
                 model: GraphicalModel,
                 temperature: float = 1.0,
                 use_energy: bool = True,
                 max_config: bool = False,
                 log_file: Optional[str] = None,
                 temperature_schedule: Optional[TemperatureSchedule] = None,
                 backend_mode: str = 'sequential',
                 backend_device: str = 'cpu',
                 hw_prob_log_shift: float = 8.0,
                 hw_shift_bias_enabled: bool = False,
                 mfc_params: Optional[dict[str, Any]] = None,
                 sampler_mode: str = 'sw',
                 float_param: Optional[dict[str, Any]] = None,
                 fix_param: Optional[dict[str, Any]] = None,
                 gumbel_param: Optional[dict[str, Any]] = None):
        """
        Initialize Gibbs sampler
        
        Args:
            model: GraphicalModel to sample from
            temperature: Initial temperature (used if no schedule provided)
            use_energy: If True, use energy formulation; if False, use probability
            max_config: If True, use exp(+E/T) sampling; else use exp(-E/T)
            log_file: Optional path to log file for factor processing details
            temperature_schedule: Optional temperature schedule for annealing
        """
        self.model = model
        self.temperature = temperature
        self.use_energy = use_energy
        self.max_config = bool(max_config)
        self.log_file = log_file
        self.temperature_schedule = temperature_schedule or ConstantTemperature(temperature)
        self.current_iteration = 0
        self.backend_mode = backend_mode
        self.backend_device_requested = backend_device
        self.backend_device_resolved = backend_device
        self.hw_prob_log_shift = float(hw_prob_log_shift)
        self.hw_shift_bias_enabled = bool(hw_shift_bias_enabled)
        self._rng = np.random.default_rng()
        self._numba_backend = None
        self.mfc_params = dict(mfc_params or {})

        self.sampler_mode = str(sampler_mode or 'sw').strip().lower()
        if self.sampler_mode not in ('sw', 'hw'):
            raise ValueError(f"Unsupported sampler_mode: {sampler_mode}")

        self.float_param = dict(float_param or {'dtype': 'float64'})
        self._float_dtype_name = str(self.float_param.get('dtype', 'float64')).strip().lower()
        self._float_dtype = {
            'float16': np.float16,
            'float32': np.float32,
            'float64': np.float64,
        }.get(self._float_dtype_name, np.float64)

        self.fix_param = dict(fix_param or {'signed': True, 'int_bits': 7, 'frac_bits': 8})
        self._fix_signed = bool(self.fix_param.get('signed', True))
        self._fix_int_bits = int(self.fix_param.get('int_bits', 7))
        self._fix_frac_bits = int(self.fix_param.get('frac_bits', 8))
        if self._fix_int_bits < 0 or self._fix_frac_bits < 0:
            raise ValueError("fix_param.int_bits and fix_param.frac_bits must be >= 0")
        self._fix_total_bits = (1 if self._fix_signed else 0) + self._fix_int_bits + self._fix_frac_bits
        if self._fix_total_bits <= 0:
            raise ValueError("fixed-point width must be > 0")
        if self._fix_signed:
            self._fix_min = -(1 << (self._fix_total_bits - 1))
            self._fix_max = (1 << (self._fix_total_bits - 1)) - 1
        else:
            self._fix_min = 0
            self._fix_max = (1 << self._fix_total_bits) - 1

        self.gumbel_param = dict(gumbel_param or {})
        self._gumbel_u_width = int(self.gumbel_param.get('u_width', 8))
        if self._gumbel_u_width < 3:
            raise ValueError("gumbel u_width must be >= 3")
        self._gumbel_entry_count = int(self.gumbel_param.get('entry_count', 1 << (self._gumbel_u_width - 2)))
        self._gumbel_g_width = int(self.gumbel_param.get('g_width', self._fix_total_bits))
        derived_entry_count = 1 << (self._gumbel_u_width - 2)
        if self._gumbel_entry_count != derived_entry_count:
            raise ValueError(f"gumbel entry_count must be 1<<(u_width-2)={derived_entry_count}")
        if self._gumbel_g_width != self._fix_total_bits:
            raise ValueError(
                f"gumbel g_width ({self._gumbel_g_width}) must match fixed width ({self._fix_total_bits})"
            )
        self._gumbel_lut_fix = self._build_gumbel_lut()
        self._hw_var_factor_shift_bias = self._build_hw_var_factor_shift_bias()

        self._mfc_factor_vars: set[int] = set()
        self._mfc_required_bias_size = 0
        self._mfc_enabled = False
        self._mfc_alpha = 1.0
        self._mfc_lambda = 0.0
        self._mfc_update_every = 1
        self._mfc_sweep_counter = 0
        self._mfc_iir_bins = np.array([], dtype=self._float_dtype)
        self._mfc_bias = np.array([], dtype=self._float_dtype)
        
        # Setup logging if log_file is provided
        if log_file:
            logging.basicConfig(
                level=logging.DEBUG,
                format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                handlers=[
                    logging.FileHandler(log_file, mode='a')
                ]
            )
            self.logger = logging.getLogger(__name__)
            self.logger.info(f"Initialized sampler with log file: {log_file}")
        else:
            self.logger = logging.getLogger(__name__)
        
        # Initialize state
        self.state = np.zeros(model.num_variables, dtype=np.int32)
        self.energy_trajectory = []
        self.sweep_energy_trajectory = []
        self.trajectory = self.sweep_energy_trajectory
        self.trajactory = self.sweep_energy_trajectory
        
        # Factor function registry (stores factory functions, not instances)
        self.factor_functions: Dict[str, Callable] = {}
        self._factor_instances: Dict[int, FactorFunction] = {}
        self._register_default_factors()
        self._build_factor_instances()
        self._init_backend()

    def _init_backend(self):
        """Initialize backend implementation based on mode/device."""
        mode = (self.backend_mode or 'sequential').strip().lower()
        requested_device = (self.backend_device_requested or 'cpu').strip().lower()

        if mode not in ('sequential', 'chromatic'):
            raise ValueError(f"Unsupported backend mode: {self.backend_mode}")

        if requested_device not in ('cpu', 'gpu'):
            raise ValueError(f"Unsupported backend device: {self.backend_device_requested}")

        self.backend_device_resolved = requested_device

        if self._mfc_enabled:
            self.backend_mode = 'sequential'
            self.backend_device_resolved = 'cpu'
            self._numba_backend = None
            return

        if not HAVE_NUMBA_BACKEND or create_numba_backend is None:
            if mode == 'chromatic':
                raise RuntimeError("Chromatic backend requires numba, but numba backend is unavailable")
            self._numba_backend = None
            if requested_device == 'gpu':
                self.backend_device_resolved = 'cpu'
            return

        self._numba_backend = create_numba_backend(
            model=self.model,
            mode=mode,
            requested_device=requested_device,
            max_config=self.max_config,
            use_energy=self.use_energy,
            hw_prob_log_shift=self.hw_prob_log_shift,
            hw_shift_bias_enabled=self.hw_shift_bias_enabled,
            sampler_mode=self.sampler_mode,
            fix_signed=self._fix_signed,
            fix_int_bits=self._fix_int_bits,
            fix_frac_bits=self._fix_frac_bits,
            gumbel_u_width=self._gumbel_u_width,
            gumbel_entry_count=self._gumbel_entry_count,
            gumbel_lut_fix=np.asarray(self._gumbel_lut_fix, dtype=np.int64),
        )
        backend_meta = getattr(self._numba_backend, 'metadata', None)
        if backend_meta is not None:
            self.backend_device_resolved = backend_meta.resolved_device
            self.backend_mode = backend_meta.mode
    
    def _register_default_factors(self):
        """Register default factor functions"""
        # Register Potts factors for different weights
        self.register_factor('Potts', lambda weight: PottsFactor(
            float(weight), use_energy=self.use_energy
        ))
        
        # Register Lin pairwise factor (absolute difference)
        self.register_factor('Lin', lambda param: LinFactor(use_energy=self.use_energy))
        
        # Register Quad pairwise factor (squared difference)
        self.register_factor('Quad', lambda param: QuadFactor(use_energy=self.use_energy))
        
        # Data factor: Assign LUT payload uses table lookup; legacy Data(...) stays uniform
        self.register_factor('Data', self._create_data_factor)

        # Pairwise QUBO factor encoded as custom type 'QUBO.Q(...)'
        self.register_factor('QUBO.Q', lambda spec: QuboQFactor(spec, use_energy=self.use_energy))

        # N-ary CNF clause factor encoded as custom type 'CNF(010...)'.
        self.register_factor('CNF', lambda spec: CNFFactor(spec, use_energy=self.use_energy))

        # Dynamic unary MFC factor (parsed as custom type name 'MFC')
        self.register_factor('MFC', self._create_mfc_factor)

    def _create_data_factor(self, factor_param: Optional[str]) -> FactorFunction:
        if factor_param and re.match(r'-?D\(\d+\)', factor_param.strip()):
            return AssignDataFactor(factor_param)
        return UniformFactor()

    def _create_mfc_factor(self, factor_param: Optional[str]) -> FactorFunction:
        return MFCBiasFactor(factor_param)

    def _get_factor_registry_name(self, factor: Factor) -> str:
        """Get factor type name used for registry lookup and diagnostics."""
        if factor.factor_type != FactorType.CUSTOM:
            return factor.factor_type.value

        if factor.factor_param:
            match = re.match(r'([\w\.]+)(?:\(|\s|$)', factor.factor_param.strip())
            if match:
                return match.group(1)

        return FactorType.CUSTOM.value

    def _build_factor_instances(self):
        """Pre-build factor function instances for all factor objects in the model."""
        self._factor_instances.clear()
        self._mfc_factor_vars.clear()
        self._mfc_required_bias_size = 0

        def register_mfc_usage(factor: Factor, factor_func: FactorFunction):
            if not isinstance(factor_func, MFCBiasFactor):
                return
            if factor.variables:
                self._mfc_factor_vars.add(int(factor.variables[0]))
            self._mfc_required_bias_size = max(self._mfc_required_bias_size, factor_func.required_bias_size)

        for var in self.model.variables:
            for factor in var.factors:
                factor_type_str = self._get_factor_registry_name(factor)
                factory = self.factor_functions.get(factor_type_str)
                if factory is None:
                    raise ValueError(
                        f"Unregistered factor type during initialization: type={factor_type_str}, "
                        f"variables={factor.variables}, factor_param={factor.factor_param}"
                    )
                factor_instance = factory(factor.factor_param)
                self._factor_instances[id(factor)] = factor_instance
                register_mfc_usage(factor, factor_instance)

        # Also ensure global-factor objects are covered in case they differ by object identity.
        for factor in self.model.get_global_factors():
            if id(factor) in self._factor_instances:
                continue
            factor_type_str = self._get_factor_registry_name(factor)
            factory = self.factor_functions.get(factor_type_str)
            if factory is None:
                raise ValueError(
                    f"Unregistered factor type during initialization: type={factor_type_str}, "
                    f"variables={factor.variables}, factor_param={factor.factor_param}"
                )
            factor_instance = factory(factor.factor_param)
            self._factor_instances[id(factor)] = factor_instance
            register_mfc_usage(factor, factor_instance)

        self._setup_mfc_runtime()

    def _setup_mfc_runtime(self):
        if not self._mfc_factor_vars:
            self._mfc_enabled = False
            self._mfc_iir_bins = np.array([], dtype=self._float_dtype)
            self._mfc_bias = np.array([], dtype=self._float_dtype)
            return

        self._mfc_enabled = True
        self._mfc_alpha = float(self.mfc_params.get('alpha', 1.0))
        self._mfc_lambda = float(self.mfc_params.get('lambda', 0.0))
        self._mfc_update_every = max(1, int(self.mfc_params.get('f', 1)))
        self._mfc_sweep_counter = 0
        self._mfc_iir_bins = np.zeros(self._mfc_required_bias_size, dtype=self._float_dtype)
        self._mfc_bias = np.zeros(self._mfc_required_bias_size, dtype=self._float_dtype)

    def _compute_mfc_bins(self) -> np.ndarray:
        if not self._mfc_factor_vars:
            return np.zeros(self._mfc_required_bias_size, dtype=self._float_dtype)
        var_indices = np.array(sorted(self._mfc_factor_vars), dtype=np.int32)
        labels = self.state[var_indices]
        bins = np.bincount(labels, minlength=self._mfc_required_bias_size).astype(self._float_dtype)
        return bins

    def _build_gumbel_lut(self) -> list:
        # Build one extra point for the upper-bound interpolation sample.
        lut = []
        u_den = float(1 << self._gumbel_u_width)
        u_eps = 1.0 / u_den
        for i in range(self._gumbel_entry_count + 1):
            u = float(i) / float(self._gumbel_entry_count)
            # u = min(max(u, u_eps), 1.0 - u_eps)
            if u == 0.0:
                u = u_eps / 4
            if u == 1.0:
                u = 1.0 - u_eps / 4
            g = -np.log(-np.log(u))
            lut.append(self._create_fx_value(float(g)))
        return lut

    def _sample_gumbel_fix(self):
        u = int(self._rng.integers(1, 1 << self._gumbel_u_width))
        lut_index = u >> 2
        linear_interp = u & 0b11

        lower = self._gumbel_lut_fix[lut_index]
        upper = self._gumbel_lut_fix[min(lut_index + 1, self._gumbel_entry_count)]

        if linear_interp == 0b00:
            addshift_input = [lower, lower, lower, lower]
        elif linear_interp == 0b01:
            addshift_input = [lower, lower, lower, upper]
        elif linear_interp == 0b10:
            addshift_input = [lower, lower, upper, upper]
        else:
            addshift_input = [lower, upper, upper, upper]

        ## use Fxp->Float->Fxp to get interpolation.
        # inter0 = self._create_fxp_value(float((addshift_input[0] + addshift_input[1]) / 2.0))
        # inter1 = self._create_fxp_value(float((addshift_input[2] + addshift_input[3]) / 2.0))
        # return self._create_fxp_value(float((inter0 + inter1) / 2.0))
        inter0 = (addshift_input[0] + addshift_input[1]) >> 1
        inter1 = (addshift_input[2] + addshift_input[3]) >> 1
        return (inter0 + inter1) >> 1

    def _sample_hw_gumbel_fix_backend(self) -> int:
        """Sample HW gumbel from backend LUT/interpolation path when available."""
        backend = self._numba_backend
        if backend is not None and hasattr(backend, 'sample_gumbel_fix_scalar'):
            return int(backend.sample_gumbel_fix_scalar(self._rng))
        return int(self._sample_gumbel_fix())

    def _create_fx_value(self, value: float):
        return int(np.round(value * (1 << self._fix_frac_bits)))

    def _build_hw_var_factor_shift_bias(self) -> np.ndarray:
        biases = np.zeros(self.model.num_variables, dtype=np.float64)
        if not self.hw_shift_bias_enabled:
            return biases

        # One-LSB guard to reduce worst-case overflow risk.
        lsb = 1.0 / float(1 << self._fix_frac_bits)
        total_budget = float(1 << self._fix_int_bits)
        for var_idx in range(self.model.num_variables):
            var = self.model.get_variable(var_idx)
            if var is None or var.combine_op != CombineOp.MULTIPLY:
                continue
            factor_count = max(1, len(var.factors))
            per_factor_bias = (total_budget / float(factor_count)) - lsb
            if per_factor_bias < 0.0:
                per_factor_bias = 0.0
            biases[var_idx] = per_factor_bias
        return biases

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
        balance_bins = self._compute_mfc_bins()
        self._mfc_iir_bins = self._mfc_alpha * balance_bins + (1.0 - self._mfc_alpha) * self._mfc_iir_bins
        self._mfc_bias = 2.0 * self._mfc_iir_bins
    
    def register_factor(self, factor_type: str, factory: Callable):
        """
        Register a factor function factory
        
        Args:
            factor_type: String identifier for the factor type
            factory: Callable that takes factor_param and returns a FactorFunction
        """
        self.factor_functions[factor_type] = factory
    
    def initialize_random(self, seed: Optional[int] = None):
        """Initialize state with random labels"""
        if seed is not None:
            self._rng = np.random.default_rng(seed)
            np.random.seed(seed)
        
        for i, var in enumerate(self.model.variables):
            self.state[i] = int(self._rng.integers(0, var.num_labels))
        self._initialize_mfc_bias()

    def initialize_state(self, state_values):
        """Initialize state from an explicit label assignment."""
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
        """Initialize all variables to a specific label"""
        self.state.fill(label)
        self._initialize_mfc_bias()
    
    def compute_conditional_energy(self, var_index: int, label: int):
        """
        Compute the conditional energy/log-probability for assigning a label to a variable
        
        Args:
            var_index: Index of the variable
            label: Label to assign
            
        Returns:
            Energy value (lower is better) or log-probability
        """
        var = self.model.get_variable(var_index)
        if var is None:
            return 0.0
        
        # Temporarily set the label
        old_label = self.state[var_index]
        self.state[var_index] = label

        try:
            if self.sampler_mode == 'hw':
                energy_fix = self._create_fx_value(0.0)
                for factor in var.factors:
                    factor_value = float(self._evaluate_factor(factor))
                    if var.combine_op == CombineOp.MULTIPLY:
                        # HW gumbel path performs exp-sampling on accumulated scores,
                        # so probability factors are converted to log-domain and shifted.
                        factor_value = np.log(max(factor_value, 1e-300))
                        if self.hw_shift_bias_enabled:
                            factor_value += float(self._hw_var_factor_shift_bias[var_index])
                        else:
                            factor_value += self.hw_prob_log_shift
                    factor_value_fix = self._create_fx_value(factor_value)
                    # HW path accumulates each partial energy in fixed-point with saturation.
                    energy_fix = energy_fix + factor_value_fix

                    if (energy_fix > self._fix_max):
                        energy_fix = self._fix_max
                        print(f"Energy overflow: var_index={var_index}, label={label}, factor={factor}, energy_fix={energy_fix}")
                        raise OverflowError("Energy overflow in fixed-point accumulation")
                    elif (energy_fix < self._fix_min):
                        energy_fix = self._fix_min
                        print(f"Energy underflow: var_index={var_index}, label={label}, factor={factor}, energy_fix={energy_fix}")
                        raise OverflowError("Energy underflow in fixed-point accumulation")
                return energy_fix

            # Combine factor values based on per-variable GGIR operator.
            if var.combine_op == CombineOp.ADD:
                energy = 0.0
            else:
                # MULTIPLY in GGIR means probability product in sampling.
                energy = 1.0

            for factor in var.factors:
                factor_value = self._evaluate_factor(factor)

                if var.combine_op == CombineOp.ADD:
                    energy += factor_value
                else:  # MULTIPLY
                    energy *= factor_value

            return energy
        finally:
            # Restore old label
            self.state[var_index] = old_label
    
    def _evaluate_factor(self, factor: Factor) -> float:
        """Evaluate a single factor given current state."""
        labels = np.array([self.state[var_idx] for var_idx in factor.variables])

        factor_func = self._factor_instances.get(id(factor))
        if factor_func is not None:
            return factor_func.evaluate(
                labels,
                model=self.model,
                factor=factor,
                mfc_bias=self._mfc_bias if self._mfc_enabled else None,
                mfc_lambda=self._mfc_lambda,
            )

        factor_type_str = self._get_factor_registry_name(factor)
        raise ValueError(
            f"Factor instance not pre-built or unregistered factor type: type={factor_type_str}, "
            f"variables={factor.variables}, factor_param={factor.factor_param}"
        )
    
    def sample_variable(self, var_index: int) -> int:
        """
        Sample a new label for a variable given current state
        
        Args:
            var_index: Index of variable to sample
            
        Returns:
            New label for the variable
        """
        var = self.model.get_variable(var_index)
        if var is None:
            return 0
        
        if self.sampler_mode == 'hw':
            energies_fix = []
            for label in range(var.num_labels):
                energies_fix.append(self.compute_conditional_energy(var_index, label))

            scores = []
            coeff = self.temperature / (1 + self.temperature)
            coeff_64 = int(64 * coeff)

            for label in range(var.num_labels):
                g_fix = self._sample_gumbel_fix()
                
                # BN probability mode has no temperature: use pure Gumbel-max in log-domain.
                if var.combine_op == CombineOp.MULTIPLY:
                    score = energies_fix[label] + g_fix
                else:
                    # Energy mode: use configured temperature
                    score_mix = energies_fix[label] * (64-coeff_64) + g_fix * coeff_64
                    score = (score_mix + 32) >> 6
                # score_fix = self._create_fxp_value(score_float)
                scores.append(score)

            if var.combine_op == CombineOp.MULTIPLY:
                return int(np.argmax(scores))
            if self.max_config:
                return int(np.argmax(scores))
            return int(np.argmin(scores))

        # Compute energy for each possible label.
        energies = np.zeros(var.num_labels, dtype=np.float64)
        for label in range(var.num_labels):
            energies[label] = self.compute_conditional_energy(var_index, label)

        energies = energies.astype(self._float_dtype, copy=False)
        
        # Convert to probabilities. For GGIR MULTIPLY variables use direct product (no exp).
        if var.combine_op == CombineOp.MULTIPLY:
            probs = energies
        elif self.use_energy:
            # P(x) ∝ exp(sign * E(x) / T), sign=-1 (default) or +1 (max_config)
            energy_sign = 1.0 if self.max_config else -1.0
            log_probs = energy_sign * energies / self.temperature
            # Numerical stability: subtract max
            log_probs -= np.max(log_probs)
            probs = np.exp(log_probs)
        else:
            # Direct probability
            probs = energies
        
        # Normalize
        probs_sum = np.sum(probs)
        if probs_sum <= 0:
            probs = np.ones(var.num_labels, dtype=self._float_dtype) / max(var.num_labels, 1)
        else:
            probs /= probs_sum
        
        # Sample from categorical distribution
        new_label = self._rng.choice(var.num_labels, p=probs)
        
        return new_label
    
    def step(self):
        """Perform one full Gibbs sampling iteration (sweep through all variables)"""
        if self._numba_backend is not None:
            self._numba_backend.sweep(
                state=self.state,
                temperature=self.temperature,
                rng=self._rng,
            )
            return

        for var_index in range(self.model.num_variables):
            new_label = self.sample_variable(var_index)
            self.state[var_index] = new_label

    def get_backend_info(self) -> Dict[str, object]:
        """Return backend runtime information."""
        info = {
            'mode': self.backend_mode,
            'requested_device': self.backend_device_requested,
            'resolved_device': self.backend_device_resolved,
            'numba_enabled': self._numba_backend is not None,
            'num_colors': len(self.model.get_color_groups()),
            'mfc_enabled': self._mfc_enabled,
            'max_config': self.max_config,
            'sampler_mode': self.sampler_mode,
        }
        return info
    
    def run(self, 
            num_iterations: int,
            burn_in: int = 0,
            thin: int = 1,
            callback: Optional[Callable] = None) -> np.ndarray:
        """
        Run Gibbs sampling
        
        Args:
            num_iterations: Number of iterations to run
            burn_in: Number of initial iterations to discard
            thin: Keep every thin-th sample
            callback: Optional callback function called after each iteration
                     callback(iteration, state, sampler)
        
        Returns:
            Array of samples (shape: [num_samples, num_variables])
        """
        samples = []
        
        for iteration in range(burn_in + num_iterations):
            # Update temperature from schedule
            self.temperature = self.temperature_schedule.get_temperature(iteration)
            self.current_iteration = iteration
            
            self.step()
            self._update_mfc_bias_if_needed()
            current_energy = None
            if self.use_energy:
                current_energy = self.compute_total_energy()
                self.sweep_energy_trajectory.append(current_energy)
            
            # Collect sample after burn-in
            if iteration >= burn_in and (iteration - burn_in) % thin == 0:
                samples.append(self.state.copy())
                if self.use_energy:
                    self.energy_trajectory.append(current_energy)
                # if self.log_file:
                #     self.logger.debug(
                #         "thin_sample iteration=%d sample_index=%d energy=%.6f state=%s",
                #         iteration,
                #         len(samples) - 1,
                #         current_energy,
                #         samples[-1].tolist(),
                #     )
            
            # Call callback
            if callback is not None:
                callback(iteration, self.state, self)

        if self.log_file:
            self.logger.info(
                "sampling_finished total_iterations=%d collected_samples=%d",
                burn_in + num_iterations,
                len(samples),
            )
            if samples:
                if self.use_energy and self.energy_trajectory:
                    self.logger.info(
                        "last_thin_sample sample_index=%d energy=%.6f state=%s",
                        len(samples) - 1,
                        self.energy_trajectory[-1],
                        samples[-1].tolist(),
                    )
                else:
                    self.logger.info(
                        "last_thin_sample sample_index=%d state=%s",
                        len(samples) - 1,
                        samples[-1].tolist(),
                    )
            self.logger.info("final_state state=%s", self.state.tolist())
        
        return np.array(samples)
    
    def get_current_state(self) -> np.ndarray:
        """Get current state"""
        return self.state.copy()
    
    def compute_total_energy(self) -> float:
        """Compute total energy by accumulating over unique factors."""
        total_energy = 0.0
        for factor_idx, factor in enumerate(self.model.get_global_factors()):
            factor_energy = self._evaluate_factor(factor)
            total_energy += factor_energy

            # log_msg = (f"Factor {factor_idx}: "
                    #   f"variables={factor.variables}, "
                    #   f"arity={factor.arity}, "
                    #   f"type={factor.factor_type.value}, "
                    #   f"id={factor.factor_param}, "
                    #   f"energy={factor_energy:.4f}, "
                    #   f"cumulative={total_energy:.4f}")
            # self.logger.debug(log_msg)
        return total_energy

    def plot_energy_trajectory(self, dataset_name: Optional[str] = None,
                               temperature_sche: Optional[str] = None,
                               iterations: Optional[int] = None,
                               filename: Optional[str] = None):
        """Plot energy trajectory and save with informative filename."""
        try:
            import matplotlib.pyplot as plt
        except ImportError:
            raise ImportError("matplotlib is required for plotting energy trajectory")
        
        if not self.energy_trajectory:
            raise ValueError("No energy trajectory data available. Run sampling first.")
        
        dataset_tag = dataset_name or 'dataset'
        iter_count = iterations if iterations is not None else len(self.energy_trajectory)
        outfile = filename or f"energy_{dataset_tag}_T{temperature_sche}_iter{iter_count}_log.png"
        outfile = os.path.abspath(outfile)

        plt.figure(figsize=(10, 5))
        plt.plot(self.energy_trajectory, label='Energy')
        plt.xlabel('Sample Index')
        plt.ylabel('Energy')
        plt.title('Energy Trajectory Over Sampling')
        plt.legend()
        plt.grid(True)
        plt.savefig(outfile, dpi=300, bbox_inches='tight')
        plt.close()
        print(f"Energy trajectory plot saved as '{outfile}'")
