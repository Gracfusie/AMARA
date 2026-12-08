"""
Parser for .ggir (Graphical Gibbs IR) format
"""

import re
from typing import Optional
from .model import (
    GraphicalModel, Variable, Factor, DataDimension,
    CombineOp, FactorType
)


class GGIRParser:
    """Parser for GGIR format files"""
    
    def __init__(self):
        self.model = GraphicalModel()
        self.current_variable: Optional[Variable] = None
        self._pending_data_factor: Optional[tuple[Variable, Factor, str]] = None
    
    def parse_file(self, filename: str) -> GraphicalModel:
        """
        Parse a .ggir file and return a GraphicalModel
        
        Args:
            filename: Path to the .ggir file
            
        Returns:
            GraphicalModel object
        """
        with open(filename, 'r') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                
                self._parse_line(line)

        if self._pending_data_factor is not None:
            raise ValueError("Factor is missing following -D(...) data line")
        
        return self.model
    
    def _parse_line(self, line: str):
        """Parse a single line of GGIR format"""

        # Data payload for previously parsed Assign factor
        if self._pending_data_factor is not None:
            if line.startswith('-D('):
                self._parse_pending_data(line)
                return
            raise ValueError(f"Expected -D(...) data line after Assign factor, got: {line}")
        
        # VP definition: VP(index) label_num */+
        if line.startswith('VP('):
            self._parse_vp_definition(line)
        
        # Factor definition: arity FactorType(params) neighbor1 neighbor2 ...
        # '$' may appear at any position in the variable-token list.
        elif re.match(r'^\d+\s+\S+', line):
            self._parse_factor(line)
        
        # Data dimension: Dxx size
        elif line.startswith('D'):
            self._parse_data_dimension(line)
    
    def _parse_vp_definition(self, line: str):
        """
        Parse VP definition line
        Format: VP(index) label_num */+
        """
        match = re.match(r'VP\((\d+)\)\s+(\d+)\s+([*+])', line)
        if not match:
            raise ValueError(f"Invalid VP definition: {line}")
        
        index = int(match.group(1))
        num_labels = int(match.group(2))
        combine_op = CombineOp.MULTIPLY if match.group(3) == '*' else CombineOp.ADD
        
        self.current_variable = Variable(
            index=index,
            num_labels=num_labels,
            combine_op=combine_op,
            factors=[]
        )
        self.model.add_variable(self.current_variable)
    
    def _parse_factor(self, line: str):
        """
        Parse factor definition line
        Formats:
            - Unary: 1 Data(Dxx) $
            - Unary (new): 1 Assign $ then next line '-D(lut_depth) data0 data1 ...'
            - Pairwise: 2 Potts(weight) neighbor $
            - N-ary: N FactorType(params) n1 n2 ... $
        """
        if self.current_variable is None:
            raise ValueError("Factor definition without preceding VP definition")
        
        # Keep trailing '$' (it denotes the current variable) and just strip whitespace
        line = line.strip()
        parts = line.split()

        if len(parts) < 2:
            raise ValueError(f"Invalid factor definition: {line}")

        arity = int(parts[0])

        # Parse factor type and parameters
        factor_spec = parts[1]
        factor_type, factor_param = self._parse_factor_spec(factor_spec)

        # Parse participating variables tokens (numbers or '$')
        variables = []
        for i in range(2, len(parts)):
            token = parts[i]
            if token == '$':
                variables.append(self.current_variable.index)
            else:
                try:
                    variables.append(int(token))
                except ValueError:
                    # Skip non-integer tokens
                    pass

        factor = Factor(
            arity=arity,
            factor_type=factor_type,
            factor_param=factor_param,
            variables=variables
        )

        # GGIR delayed-data format: data arrives on next line as -D(...)
        if factor_spec in ('Assign', 'MFC'):
            self._pending_data_factor = (self.current_variable, factor, factor_spec)
            return

        # Only attach to the min-index variable to avoid duplication
        # min_var_index = min(factor.variables)
        # if self.current_variable.index == min_var_index:
        self.current_variable.factors.append(factor)
        
        # Register globally (de-duplicated by variable tuple)
        self.model.register_global_factor(factor)
    
    def _parse_factor_spec(self, spec: str) -> tuple[FactorType, Optional[str]]:
        """
        Parse factor specification like 'Data(D0)' or 'Potts(1)'
        
        Returns:
            (FactorType, factor_param)
        """
        match = re.match(r'(\w+)\(([^)]*)\)', spec)
        if not match:
            if spec == 'Assign':
                return FactorType.DATA, None
            return FactorType.CUSTOM, spec
        
        type_name = match.group(1)
        param = match.group(2)
        
        if type_name == 'Data':
            return FactorType.DATA, param
        elif type_name == 'Potts':
            return FactorType.POTTS, param
        else:
            return FactorType.CUSTOM, spec

    def _parse_pending_data(self, line: str):
        """
        Parse delayed payload line for Assign/MFC factors.
        Format: -D(lut_depth) data0 data1 ...
        """
        if self._pending_data_factor is None:
            raise ValueError(f"Unexpected data line without pending factor: {line}")

        match = re.match(r'-D\((\d+)\)\s*(.*)', line)
        if not match:
            raise ValueError(f"Invalid Assign data format: {line}")

        lut_depth = int(match.group(1))
        data_tokens = match.group(2).split()

        owner_var, factor, factor_spec = self._pending_data_factor
        payload = f"D({lut_depth}) {' '.join(data_tokens)}".strip()
        if factor_spec == 'MFC':
            factor.factor_param = f"MFC {payload}".strip()
        else:
            factor.factor_param = payload

        owner_var.factors.append(factor)
        self.model.register_global_factor(factor)

        self._pending_data_factor = None
    
    def _parse_data_dimension(self, line: str):
        """
        Parse data dimension line
        Format: Dxx size
        """
        parts = line.split()
        if len(parts) != 2:
            return
        
        try:
            name = parts[0]
            size = int(parts[1])
            data_dim = DataDimension(name=name, size=size)
            self.model.add_data_dimension(data_dim)
        except ValueError:
            pass


def load_model(filename: str) -> GraphicalModel:
    """
    Convenience function to load a graphical model from file
    
    Args:
        filename: Path to .ggir file
        
    Returns:
        GraphicalModel object
    """
    parser = GGIRParser()
    return parser.parse_file(filename)
