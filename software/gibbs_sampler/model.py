"""
Data structures for probabilistic graphical model representation
"""

from dataclasses import dataclass
from typing import List, Tuple, Optional
from enum import Enum
from itertools import combinations
import networkx as nx


class CombineOp(Enum):
    """Factor combination operation"""
    MULTIPLY = '*'  # Multiply factors (typical for probability)
    ADD = '+'       # Add factors (for log-probability or energy)


class FactorType(Enum):
    """Types of factor functions"""
    DATA = 'Data'        # Unary factor
    POTTS = 'Potts'      # Pairwise Potts potential
    CUSTOM = 'Custom'    # Custom factor function


@dataclass
class Factor:
    """
    Represents a factor in the graphical model
    
    Attributes:
        arity: Number of variables in the factor (1=unary, 2=pairwise, etc.)
        factor_type: Type of the factor function
        factor_param: Identifier for the factor (e.g., data index, weight value)
        variables: Sorted list of variable indices involved in this factor
    """
    arity: int
    factor_type: FactorType
    factor_param: Optional[str]
    variables: List[int]
    
    def __repr__(self):
        return f"Factor(arity={self.arity}, type={self.factor_type.value}, id={self.factor_param}, vars={self.variables})"


@dataclass
class Variable:
    """
    Represents a random variable in the graphical model
    
    Attributes:
        index: Variable index (0-based)
        num_labels: Number of possible labels/states
        combine_op: How to combine factors (* or +)
        factors: List of factors involving this variable
        current_label: Current assigned label during sampling
    """
    index: int
    num_labels: int
    combine_op: CombineOp
    factors: List[Factor]
    current_label: int = 0
    
    def __repr__(self):
        return f"VP({self.index}): {self.num_labels} labels, {len(self.factors)} factors"


@dataclass
class DataDimension:
    """
    Data dimension specification
    
    Attributes:
        name: Data identifier (e.g., 'D0', 'D1')
        size: Size of the data dimension
    """
    name: str
    size: int


class GraphicalModel:
    """
    Complete graphical model representation
    """
    
    def __init__(self):
        self.variables: List[Variable] = []
        self.data_dimensions: List[DataDimension] = []
        self.num_variables = 0
        # Global, de-duplicated factor list for energy accumulation
        # Stored as tuples of (owner_var_index, Factor)
        self._global_factors: List[tuple[int, Factor]] = []
        # Registry to avoid duplicate pairwise factors
        self._factor_keys: set = set()
        # Cache for dependency graph / coloring built from global factors
        self._dependency_graph_cache = None
        self._coloring_cache = None
    
    def add_variable(self, variable: Variable):
        """Add a variable to the model"""
        self.variables.append(variable)
        self.num_variables += 1
        self._dependency_graph_cache = None
        self._coloring_cache = None
    
    def add_data_dimension(self, data_dim: DataDimension):
        """Add a data dimension specification"""
        self.data_dimensions.append(data_dim)
    
    def get_variable(self, index: int) -> Optional[Variable]:
        """Get variable by index"""
        if 0 <= index < self.num_variables:
            return self.variables[index]
        return None
    
    def get_neighbors(self, var_index: int) -> List[int]:
        """Get all neighbor variable indices"""
        neighbors = set()
        var = self.get_variable(var_index)
        if var:
            for factor in var.factors:
                neighbors.update(factor.neighbors)
        return sorted(list(neighbors))
    
    def __repr__(self):
        return f"GraphicalModel({self.num_variables} variables, {len(self.data_dimensions)} data dims)"

    # ---- Global factor registry (unique factors for total energy) ----
    def _make_factor_key(self, factor: Factor):
        """Create a unique key for a factor to prevent duplicates.
        Uses sorted variable indices as the primary key.
        """
        var_tuple = tuple(sorted(factor.variables))
        return (var_tuple, factor.factor_type, factor.factor_param)

    def register_global_factor(self, factor: Factor):
        """Register a factor into a global unique list for energy accumulation.
        Each factor is added exactly once, regardless of which variable's parsing triggers the addition.
        """
        key = self._make_factor_key(factor)
        if key in self._factor_keys:
            return
        self._factor_keys.add(key)
        self._global_factors.append(factor)
        self._dependency_graph_cache = None
        self._coloring_cache = None

    def get_global_factors(self) -> List[Factor]:
        """Get the global, de-duplicated factor list."""
        return self._global_factors

    def build_dependency_graph(self):
        """Build dependency graph where nodes are variables and each factor induces a clique."""
        if self._dependency_graph_cache is not None:
            return self._dependency_graph_cache

        dep_graph = nx.Graph()
        dep_graph.add_nodes_from(range(self.num_variables))

        for factor in self.get_global_factors():
            if len(factor.variables) < 2:
                continue
            for u, v in combinations(factor.variables, 2):
                dep_graph.add_edge(int(u), int(v))

        self._dependency_graph_cache = dep_graph
        return dep_graph

    def greedy_coloring(self, strategy: str = 'largest_first') -> dict[int, int]:
        """Run heuristic coloring on dependency graph via NetworkX greedy_color."""
        if self._coloring_cache is None:
            dep_graph = self.build_dependency_graph()
            self._coloring_cache = nx.greedy_color(dep_graph, strategy=strategy)
        return self._coloring_cache

    def get_color_groups(self, strategy: str = 'largest_first') -> List[List[int]]:
        """Return variables grouped by color id, with stable sorted order."""
        color_dict = self.greedy_coloring(strategy=strategy)
        groups = {}
        for var_idx, color in color_dict.items():
            groups.setdefault(color, []).append(var_idx)

        grouped_vars = []
        for color in sorted(groups):
            grouped_vars.append(sorted(groups[color]))
        return grouped_vars
