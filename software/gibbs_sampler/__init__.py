"""
Gibbs Sampler for Graphical Models

A flexible and efficient Gibbs sampling framework for probabilistic graphical models.
"""

from .model import (
    GraphicalModel,
    Variable,
    Factor,
    DataDimension,
    CombineOp,
    FactorType
)

from .parser import GGIRParser, load_model

from .sampler import (
    GibbsSampler,
    FactorFunction,
    PottsFactor,
    UniformFactor
)

from .temperature_schedule import (
    TemperatureSchedule,
    ConstantTemperature,
    LinearCooling,
    ExponentialCooling,
    GeometricCooling,
    LogarithmicCooling,
    StepCooling,
    CustomSchedule,
    create_schedule
)

# Try to import optimized sampler (requires numba)
try:
    from .optimized_sampler import (
        NumbaBackendSampler,
        create_numba_backend,
        HAVE_NUMBA_BACKEND,
        OptimizedGibbsSampler,
        create_optimized_sampler,
    )
    HAVE_OPTIMIZED = True
except ImportError:
    HAVE_OPTIMIZED = False
    NumbaBackendSampler = None
    create_numba_backend = None
    HAVE_NUMBA_BACKEND = False
    OptimizedGibbsSampler = None
    create_optimized_sampler = None

__version__ = '0.1.0'

__all__ = [
    'GraphicalModel',
    'Variable',
    'Factor',
    'DataDimension',
    'CombineOp',
    'FactorType',
    'GGIRParser',
    'load_model',
    'GibbsSampler',
    'FactorFunction',
    'PottsFactor',
    'UniformFactor',
    'TemperatureSchedule',
    'ConstantTemperature',
    'LinearCooling',
    'ExponentialCooling',
    'GeometricCooling',
    'LogarithmicCooling',
    'StepCooling',
    'CustomSchedule',
    'create_schedule',
    'NumbaBackendSampler',
    'create_numba_backend',
    'HAVE_NUMBA_BACKEND',
    'OptimizedGibbsSampler',
    'create_optimized_sampler',
    'HAVE_OPTIMIZED',
]
