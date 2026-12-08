'''
26/02/26: the basic implementation, tsp n=8

usage: python fuse_to_ir.py [output_dir] [n]
'''

import numpy as np
import sys

def gen_mat(n, min_val, max_val):
    """Generate a random cost matrix for TSP. 
    problems/tsp.py:100-106"""
    mat = np.random.randint(min_val, max_val + 1, size=(n, n))
    mat = np.triu(mat, k=1)
    print("Cost Matrix:")
    print(mat)
    return mat

class TspIsingQUBOModel:
        def __init__(self, n):
            self.num_spin = n*n
            self.J = {}  # edge weights: {(i, j): value}
            self.h = {}  # node weights: {i: value}

        def add_edge_weight(self, i, j, value):
            key = tuple(sorted((i, j)))
            self.J[key] = self.J.get(key, 0) + value

        def add_node_weight(self, i, value):
            self.h[i] = self.h.get(i, 0) + value

        def __repr__(self):
            return f"TspIsingQUBOModel(num_spin={self.num_spin}, J={self.J}, h={self.h})"

def build_model(n, costMat):
    model = TspIsingQUBOModel(n)

    punish_val = 10
    # 1. Valid Constraints, each city visited exactly once
    # for each city i, sum of x[i][j] over j = 1
    # cost: for each row, (sum - 1)^2
    for i in range(n):
        # sum^2
        for j1 in range(n):
            for j2 in range(j1 + 1, n):
                idx1 = i * n + j1
                idx2 = i * n + j2
                model.add_edge_weight(idx1, idx2, punish_val)
        # sum^2 - 2*sum
        for j in range(n):
            idx = i * n + j
            model.add_node_weight(idx, -punish_val)
    
    # 2. Valid Constraints, each time step has exactly one city
    # for each time step j, sum of x[i][j] over i = 1
    for j in range(n):
        # sum^2
        for i1 in range(n):
            for i2 in range(i1 + 1, n):
                idx1 = i1 * n + j
                idx2 = i2 * n + j
                model.add_edge_weight(idx1, idx2, punish_val)
        # sum^2 - 2*sum
        for i in range(n):
            idx = i * n + j
            model.add_node_weight(idx, -punish_val)

    # 3. Cost terms
    # For each pair of cities (u, v), give cost for any sigma[u][t] and sigma[v][t+1]
    for u in range(n):
        for v in range(u + 1, n):
            # u->v
            for t in range(n):
                idx_u = u * n + t
                idx_v = v * n + ((t + 1) % n)
                model.add_edge_weight(idx_u, idx_v, costMat[u][v])
            # for t in range(n-1):
            #     idx_u = u * n + t
            #     idx_v = v * n + (t + 1)
            #     model.add_edge_weight(idx_u, idx_v, costMat[u][v])
            # v->u
            for t in range(n):
                idx_v = v * n + t
                idx_u = u * n + ((t + 1) % n)
                model.add_edge_weight(idx_v, idx_u, costMat[u][v])
            # for t in range(n-1):
            #     idx_v = v * n + t
            #     idx_u = u * n + (t + 1)
            #     model.add_edge_weight(idx_v, idx_u, costMat[u][v])

    # print(model)
    return model

def generate_qubo_ir(model, output_file=None):

    # Generate IR output
    lines = []

    for i in range(model.num_spin):
        lines.append(f"VP({i}) 2 +")

        # unary factor
        if i in model.h:
            lines.append(f"1 Assign $")
            lines.append(f"-D(2) 0 {model.h[i]}")

        # pairwise factor
        for j in range(model.num_spin):
            if i == j:
                continue
            key = tuple(sorted((i, j)))
            if key in model.J:
                lines.append(f"2 QUBO.Q({model.J[key]}) {j} $")
    
    # lines.append("explicit_data")
    # for i in range(model.num_spin):
    #     if i in model.h:
    #         lines.append(f"D{i} 2 0 {model.h[i]}")

    output_text = '\n'.join(lines)

    if output_file:
        output_file = f"{output_file}_qubo.ggir"
        with open(output_file, 'w') as f:
            f.write(output_text)
        print(f"QUBO IR generated and saved to {output_file}")
    else:
        print(output_text)

def generate_ising_ir(model, output_file=None):
    lines = []
    for i in range(model.num_spin):
        lines.append(f"VP({i}) 2 +")

        # unary factor
        ising_h = 0
        for j in range(model.num_spin):
            if i == j:
                if i in model.h:
                    ising_h += model.h[i] / 2
            else:
                key = tuple(sorted((i, j)))
                if key in model.J:
                    ising_h += model.J[key] / 4
        if ising_h != 0:
            lines.append(f"1 Assign $")
            # lines.append(f"-D {-ising_h} {ising_h}")
            lines.append(f"-D(2) 0 {2*ising_h}")

        # pairwise factor
        for j in range(model.num_spin):
            if i == j:
                continue
            key = tuple(sorted((i, j)))
            if key in model.J:
                ising_J = model.J[key] / 4
                # lines.append(f"2 Ising({ising_J}) {j} $")
                lines.append(f"2 Potts({2*ising_J}) {j} $")
    output_text = '\n'.join(lines)
    if output_file:
        output_file = f"{output_file}_ising.ggir"
        with open(output_file, 'w') as f:
            f.write(output_text)
        print(f"Ising IR generated and saved to {output_file}")
    else:        
        print(output_text)

def generate_gg_matrix(costMat, output_file=None):
    """Save TSP cost matrix into a .gg companion file."""
    matrix_text = np.array2string(costMat, separator=' ')
    output_text = f"Cost Matrix\n{matrix_text}\n"

    if output_file:
        output_path = f"{output_file}.gg"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"GG matrix saved to {output_path}")
    else:
        print(output_text)

def main():
    output_dir = sys.argv[1] if len(sys.argv) > 1 else None
    if not output_dir:
        print("\n(Use second argument to specify output directory)", file=sys.stderr)

    n = int(sys.argv[2]) if len(sys.argv) > 2 else 3

    costMat = gen_mat(n,1,10)
    output_file = f"{output_dir}/tsp_{n}"
    model = build_model(n, costMat)
    generate_gg_matrix(costMat=costMat, output_file=output_file)
    generate_qubo_ir(model=model, output_file=output_file)
    generate_ising_ir(model=model, output_file=output_file)


if __name__ == "__main__":
    main()
