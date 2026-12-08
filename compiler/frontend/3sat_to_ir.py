#!/usr/bin/env python3
"""
3SAT DIMACS CNF to GGIR converter.

usage: python 3sat_to_ir.py [output_dir] [instance_name]
"""

import os
import sys

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))


def parse_dimacs_cnf(file_path):
    num_variables = None
    num_clauses = None
    clauses = []

    with open(file_path, 'r') as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith('c'):
                continue
            if line.startswith('%'):
                break

            if line.startswith('p'):
                parts = line.split()
                if len(parts) < 4 or parts[1] != 'cnf':
                    raise ValueError(f"Invalid DIMACS header: {line}")
                num_variables = int(parts[2])
                num_clauses = int(parts[3])
                continue

            ints = [int(tok) for tok in line.split()]
            if not ints:
                continue

            if ints == [0]:
                break

            if ints[-1] != 0:
                raise ValueError(f"Clause line must end with 0: {line}")

            literals = ints[:-1]
            if not literals:
                continue

            clauses.append(literals)

    if num_variables is None or num_clauses is None:
        raise ValueError("Missing 'p cnf <num_variables> <num_clauses>' header")

    if num_clauses != len(clauses):
        raise ValueError(
            f"Clause count mismatch: header={num_clauses}, parsed={len(clauses)}"
        )

    return num_variables, clauses


def clause_to_factor(literals):
    """
    Convert one CNF clause to GGIR custom factor descriptor.

    For each literal in a clause, the factor outputs high energy only at the
    unique unsatisfied assignment of that clause. The bit string in CNF(...) is
    written in ascending variable-index order.
    """
    lit_by_var = {}
    for lit in literals:
        var_idx = abs(lit) - 1  # DIMACS variables are 1-indexed; GGIR uses 0-indexed.
        if var_idx in lit_by_var:
            raise ValueError(f"Duplicated variable in clause: {literals}")
        lit_by_var[var_idx] = lit

    factor_vars = sorted(lit_by_var.keys())

    unsat_bits = []
    for var_idx in factor_vars:
        lit = lit_by_var[var_idx]
        # positive literal x is unsatisfied at x=0; negative literal ~x at x=1.
        unsat_bits.append('0' if lit > 0 else '1')

    factor_name = f"CNF({''.join(unsat_bits)})"
    return factor_vars, factor_name


def build_variable_factors(num_variables, clauses):
    vp_factors = [[] for _ in range(num_variables)]

    for literals in clauses:
        factor_vars, factor_name = clause_to_factor(literals)
        arity = len(factor_vars)

        for pos, owner in enumerate(factor_vars):
            left_vars = factor_vars[:pos]
            right_vars = factor_vars[pos + 1 :]

            tokens = [str(arity), factor_name]
            tokens.extend(str(v) for v in left_vars)
            tokens.append('$')
            tokens.extend(str(v) for v in right_vars)
            vp_factors[owner].append(' '.join(tokens))

    return vp_factors


def generate_ggir(num_variables, vp_factors, output_file=None):
    lines = []

    for var_idx in range(num_variables):
        lines.append(f"VP({var_idx}) 2 +")
        lines.extend(vp_factors[var_idx])

    output_text = '\n'.join(lines)

    if output_file:
        with open(output_file, 'w') as f:
            f.write(output_text)
        print(f"GGIR generated and saved to {output_file}")
    else:
        print(output_text)

    return output_text


def generate_global_ggir(clauses, output_file=None):
    lines = []

    for literals in clauses:
        factor_vars, factor_name = clause_to_factor(literals)
        arity = len(factor_vars)
        tokens = [str(arity), factor_name]
        tokens.extend(str(v) for v in factor_vars)
        lines.append(' '.join(tokens))

    output_text = '\n'.join(lines)

    if output_file:
        with open(output_file, 'w') as f:
            f.write(output_text)
        print(f"Global GGIR generated and saved to {output_file}")
    else:
        print(output_text)

    return output_text


def resolve_input_path(instance_name):
    if os.path.isabs(instance_name):
        return instance_name
    if os.path.exists(instance_name):
        return instance_name

    dataset_dir = os.path.join(CURRENT_DIR, '../../app/3sat')
    return os.path.join(dataset_dir, instance_name)


def main():
    output_dir = sys.argv[1] if len(sys.argv) > 1 else '.'
    instance_name = sys.argv[2] if len(sys.argv) > 2 else None

    if not instance_name:
        print("Usage: python 3sat_to_ir.py [output_dir] [instance_name]", file=sys.stderr)
        print("Example: python 3sat_to_ir.py ../frontend_gen uf20-01.cnf", file=sys.stderr)
        sys.exit(1)

    input_path = resolve_input_path(instance_name)
    if not os.path.exists(input_path):
        raise FileNotFoundError(f"3SAT CNF instance not found: {input_path}")

    os.makedirs(output_dir, exist_ok=True)
    output_prefix = os.path.splitext(os.path.basename(instance_name))[0]
    output_file = os.path.join(output_dir, f"3sat_{output_prefix}.ggir")

    num_variables, clauses = parse_dimacs_cnf(input_path)
    vp_factors = build_variable_factors(num_variables, clauses)
    generate_ggir(num_variables, vp_factors, output_file=output_file)
    generate_global_ggir(clauses, output_file=os.path.join(output_dir, f"3sat_{output_prefix}_gl.ggir"))


if __name__ == '__main__':
    main()
