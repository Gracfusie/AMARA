"""
Temperature scheduling for Gibbs sampling
Supports constant, linear, exponential, and custom temperature schedules
"""

from typing import Optional, Callable
import numpy as np


class TemperatureSchedule:
    """Base class for temperature schedules"""
    
    def get_temperature(self, iteration: int) -> float:
        """
        Get temperature at given iteration
        
        Args:
            iteration: Current iteration number (0-based)
            
        Returns:
            Temperature value
        """
        raise NotImplementedError


class ConstantTemperature(TemperatureSchedule):
    """Constant temperature (default behavior)"""
    
    def __init__(self, temperature: float = 1.0):
        self.temperature = temperature
    
    def get_temperature(self, iteration: int) -> float:
        return self.temperature


class LinearCooling(TemperatureSchedule):
    """Linear temperature decrease: T(t) = T_init - (T_init - T_final) * t / t_max"""
    
    def __init__(self, 
                 initial_temp: float = 1.0,
                 final_temp: float = 0.1,
                 total_iterations: int = 1000):
        """
        Args:
            initial_temp: Starting temperature
            final_temp: Final temperature (minimum)
            total_iterations: Total number of iterations for cooling
        """
        self.initial_temp = initial_temp
        self.final_temp = final_temp
        self.total_iterations = total_iterations
        self.slope = (final_temp - initial_temp) / total_iterations
    
    def get_temperature(self, iteration: int) -> float:
        if iteration >= self.total_iterations:
            return self.final_temp
        return self.initial_temp + self.slope * iteration


class ExponentialCooling(TemperatureSchedule):
    """Exponential temperature decrease: T(t) = T_init * exp(-decay_rate * t)"""
    
    def __init__(self,
                 initial_temp: float = 1.0,
                 final_temp: float = 0.1,
                 total_iterations: int = 1000):
        """
        Args:
            initial_temp: Starting temperature
            final_temp: Target final temperature
            total_iterations: Iterations to reach final temperature
        """
        self.initial_temp = initial_temp
        self.final_temp = final_temp
        # Calculate decay rate to reach final_temp at total_iterations
        self.decay_rate = -np.log(final_temp / initial_temp) / total_iterations
    
    def get_temperature(self, iteration: int) -> float:
        temp = self.initial_temp * np.exp(-self.decay_rate * iteration)
        return max(temp, self.final_temp)


class GeometricCooling(TemperatureSchedule):
    """Geometric temperature decrease: T(t) = T_init * alpha^t"""
    
    def __init__(self,
                 initial_temp: float = 1.0,
                 cooling_rate: float = 0.95,
                 min_temp: float = 0.01):
        """
        Args:
            initial_temp: Starting temperature
            cooling_rate: Multiplicative factor per iteration (0 < alpha < 1)
            min_temp: Minimum temperature (floor)
        """
        if not 0 < cooling_rate < 1:
            raise ValueError("cooling_rate must be between 0 and 1")
        self.initial_temp = initial_temp
        self.cooling_rate = cooling_rate
        self.min_temp = min_temp
    
    def get_temperature(self, iteration: int) -> float:
        temp = self.initial_temp * (self.cooling_rate ** iteration)
        return max(temp, self.min_temp)


class LogarithmicCooling(TemperatureSchedule):
    """Logarithmic cooling: T(t) = T_init / log(t + c)"""
    
    def __init__(self,
                 initial_temp: float = 1.0,
                 constant: float = 2.0,
                 min_temp: float = 0.01):
        """
        Args:
            initial_temp: Starting temperature scale
            constant: Offset constant (c > 1 to avoid division by zero)
            min_temp: Minimum temperature
        """
        self.initial_temp = initial_temp
        self.constant = max(constant, 2.0)
        self.min_temp = min_temp
    
    def get_temperature(self, iteration: int) -> float:
        temp = self.initial_temp / np.log(iteration + self.constant)
        return max(temp, self.min_temp)


class StepCooling(TemperatureSchedule):
    """Step-wise cooling: reduce temperature every N iterations"""
    
    def __init__(self,
                 initial_temp: float = 1.0,
                 step_size: int = 100,
                 cooling_factor: float = 0.8,
                 min_temp: float = 0.01):
        """
        Args:
            initial_temp: Starting temperature
            step_size: Number of iterations per step
            cooling_factor: Multiplicative factor per step
            min_temp: Minimum temperature
        """
        self.initial_temp = initial_temp
        self.step_size = step_size
        self.cooling_factor = cooling_factor
        self.min_temp = min_temp
    
    def get_temperature(self, iteration: int) -> float:
        num_steps = iteration // self.step_size
        temp = self.initial_temp * (self.cooling_factor ** num_steps)
        return max(temp, self.min_temp)


class CustomSchedule(TemperatureSchedule):
    """Custom temperature schedule using a user-provided function"""
    
    def __init__(self, schedule_fn: Callable[[int], float]):
        """
        Args:
            schedule_fn: Function that takes iteration and returns temperature
        """
        self.schedule_fn = schedule_fn
    
    def get_temperature(self, iteration: int) -> float:
        return self.schedule_fn(iteration)


def create_schedule(schedule_type: str, **kwargs) -> TemperatureSchedule:
    """
    Factory function to create temperature schedules
    
    Args:
        schedule_type: Type of schedule ('constant', 'linear', 'exponential', 
                       'geometric', 'logarithmic', 'step')
        **kwargs: Parameters for the specific schedule
        
    Returns:
        TemperatureSchedule instance
    """
    schedule_type = schedule_type.lower()
    
    if schedule_type == 'constant':
        return ConstantTemperature(**kwargs)
    elif schedule_type == 'linear':
        return LinearCooling(**kwargs)
    elif schedule_type == 'exponential':
        return ExponentialCooling(**kwargs)
    elif schedule_type == 'geometric':
        return GeometricCooling(**kwargs)
    elif schedule_type == 'logarithmic':
        return LogarithmicCooling(**kwargs)
    elif schedule_type == 'step':
        return StepCooling(**kwargs)
    else:
        raise ValueError(f"Unknown schedule type: {schedule_type}")
