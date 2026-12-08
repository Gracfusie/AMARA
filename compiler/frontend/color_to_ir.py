'''
26/03/03: graph coloring IR generator based on Integer_State_Optimization_Framework graph_coloring mapping

usage: python color_to_ir.py [output_dir] [instance_name]
'''

import os
import sys
import ast

chromatic_numbers = {
    # COLOR graphs
    'jean.col': 10,
    'anna.col': 11,
    'huck.col': 11,
    'david.col': 11,
    'homer.col': 13,
    'myciel5.col': 6,
    'myciel6.col': 7,
    'queen5_5.col': 5,
    'queen6_6.col': 7,
    'queen7_7.col': 7,
    'queen8_8.col': 9,
    'queen9_9.col': 10,
    'queen8_12.col': 12,
    'queen11_11.col': 11,
    'queen13_13.col': 13,
    # Citations graphs
    'cora.cites': 5,
    'citeseer.cites': 6,
    'pubmed.cites': 8,
    'test_example.col':2,
    'flat1000_50_0.col.b' : 50, 
    'flat1000_60_0.col.b' : 60, 
    'flat1000_76_0.col.b' : 76, 
    'flat300_20_0.col.b' : 20, 
    'flat300_26_0.col.b' : 26, 
    'flat300_28_0.col.b' : 28, 
    'fpsol2.i.1.col': 65,
    'fpsol2.i.2.col': 30,
    'fpsol2.i.3.col': 30, 
    'inithx.i.1.col': 54,
    'inithx.i.2.col': 31,
    'inithx.i.3.col': 31, 
    'le450_15a.col' : 15,
    'le450_15b.col' : 15,
    'le450_15c.col' : 15, 
    'le450_15d.col' : 15, 
    'le450_25a.col' : 25, 
    'le450_25b.col' : 25, 
    'le450_25c.col' : 25, 
    'le450_25d.col' : 25, 
    'le450_5a.col'  :  5, 
    'le450_5b.col'  : 5, 
    'le450_5c.col' : 5, 
    'le450_5d.col' : 5, 
    'mulsol.i.1.col' : 49, 
    'mulsol.i.2.col' : 31, 
    'mulsol.i.3.col': 31, 
    'mulsol.i.4.col' : 31, 
    'mulsol.i.5.col' : 31, 
    'zeroin.i.1.col' : 49, 
    'zeroin.i.2.col' : 30, 
    'zeroin.i.3.col' : 30, 
    'anna.col' : 11, 
    'david.col' : 11, 
    'homer.col' : 13, 
    'huck.col' : 11, 
    'jean.col' : 10, 
    'games120.col' : 9, 
    'miles1000.col' : 42, 
    'miles1500.col' : 73, 
    'miles250.col' : 8, 
    'miles500.col' : 20, 
    'miles750.col' : 31, 
    'queen11_11.col' : 11, 
    'queen13_13.col' : 13, 
    'queen5_5.col' : 5, 
    'queen6_6.col' : 7, 
    'queen7_7.col' : 7, 
    'queen8_12.col' : 12, 
    'queen8_8.col' : 9, 
    'queen9_9.col' : 10, 
    'myciel3.col' : 4, 
    'myciel4.col' : 5, 
    'myciel5.col' : 6, 
    'myciel6.col' : 7, 
    'myciel7.col' : 8,
    'cora.col':5,
    'citeseer.col':6,
    'pubmed_graph.col':8
}

# A, B values
ising_opt= {'anna': [0.5, 6], 
            'david': [0.25, 6], 
            'huck': [0.25, 2], 
            'myciel3': [2, 6], 
            'myciel4': [2, 6], 
            'myciel5': [0.5, 2], 
            'myciel6': [0.25, 2], 
            'myciel7': [0.25, 4], 
            'queen11_11': [0.5, 8], 
            'queen13_13': [0.5, 8], 
            'queen5_5': [0.5, 6], 
            'queen6_6': [0.5, 4], 
            'queen7_7': [0.25, 4], 
            'queen8_12': [0.25, 4], 
            'queen8_8': [0.5, 8], 
            'queen9_9': [0.25, 4],
            'cora':[0.25, 32],
            'citeseer':[0.25, 32], 
            'pubmed_graph':[0.25, 32]
}

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))


def parse_dimacs(file_path):
    nodes = set()
    edges = []
    seen_undirected = set()
    with open(file_path, 'r') as file:
        lines = file.readlines()

    for line in lines:
        if line.startswith('c') or line.startswith('p'):
            continue
        if line.startswith('e'):
            parts = line.split()
            u = int(parts[1])
            v = int(parts[2])
            key = (u, v) if u <= v else (v, u)
            if key in seen_undirected:
                nodes.add(u)
                nodes.add(v)
                continue
            seen_undirected.add(key)
            edges.append((u, v))
            nodes.add(u)
            nodes.add(v)
    return nodes, edges

def create_ising_hamiltonian_optm(nodes, edges, num_colors, device, A, B):
    Q = {}
    unique_spins = []
    sorted_nodes = sorted(list(nodes))

    for node in range(min(sorted_nodes), max(sorted_nodes) + min(sorted_nodes)):
        for j in range(1, num_colors + 1):
            unique_spins.append((node, j))

    for v in nodes:
        for i in range(1, num_colors + 1):
            Q[(v, i, v, i)] = Q.get((v, i, v, i), 0) - B
            for j in range(1, num_colors + 1):
                if i != j:
                    Q[(v, i, v, j)] = Q.get((v, i, v, j), 0) + B

    for (u, v) in edges:
        for i in range(1, num_colors + 1):
            Q[(u, i, v, i)] = Q.get((u, i, v, i), 0) + A
            Q[(v, i, u, i)] = Q.get((v, i, u, i), 0) + A

    return Q, unique_spins, None


class GraphColoringIsingQUBOModel:
    def __init__(self, num_spin):
        self.num_spin = num_spin
        self.J = {}
        self.h = {}

    def add_edge_weight(self, i, j, value):
        key = tuple(sorted((i, j)))
        self.J[key] = self.J.get(key, 0) + value

    def add_node_weight(self, i, value):
        self.h[i] = self.h.get(i, 0) + value

    def __repr__(self):
        return (
            "GraphColoringIsingQUBOModel("
            f"num_spin={self.num_spin}, "
            f"J={len(self.J)}, h={len(self.h)})"
        )


class GraphColoringPottsModel:
    def __init__(self, num_nodes, num_colors):
        self.num_nodes = num_nodes
        self.num_colors = num_colors
        self.J = {}

    def add_edge_weight(self, i, j, value):
        key = tuple(sorted((i, j)))
        self.J[key] = self.J.get(key, 0) + value

    def __repr__(self):
        return (
            "GraphColoringPottsModel("
            f"num_nodes={self.num_nodes}, "
            f"num_colors={self.num_colors}, "
            f"edges={len(self.J)})"
        )


def node_color_to_index(node_id, color_id, num_colors):
    return int((color_id - 1) + (node_id - 1) * num_colors)


def load_graph_coloring_problem(dataset_dir, instance_name):
    instance_path = os.path.join(dataset_dir, instance_name)
    if not os.path.exists(instance_path):
        raise FileNotFoundError(f"Graph coloring instance not found: {instance_path}")

    nodes, edges = parse_dimacs(instance_path)
    if instance_name not in chromatic_numbers:
        raise KeyError(
            f"Missing chromatic number for '{instance_name}'. "
            "Please add it to chromatic_numbers in graph_coloring_mapping_util.py"
        )
    num_colors = chromatic_numbers[instance_name]
    return instance_path, nodes, edges, num_colors


def build_model(dataset_dir, instance_name, A, B, device='cpu'):
    instance_path, nodes, edges, num_colors = load_graph_coloring_problem(dataset_dir, instance_name)

    num_spin = len(nodes) * num_colors

    if num_spin > 4096:
        # pass
        print("Number of spins exceeds 4096, pass it.")
        return None, nodes, edges

    model = GraphColoringIsingQUBOModel(num_spin=num_spin)

    # 1. Valid Constraints, node has exactly one color
    for v in nodes:
        for i in range(1, num_colors + 1):
            model.add_node_weight(node_color_to_index(v, i, num_colors), -B)
        for i1 in range(1, num_colors + 1):
            for i2 in range(i1 + 1, num_colors + 1):
                model.add_edge_weight(node_color_to_index(v, i1, num_colors), node_color_to_index(v, i2, num_colors), 2*B)
    # 2. Problem Constraints, adjacent nodes cannot have the same color
    for (u, v) in edges:
        for i in range(1, num_colors + 1):
            model.add_edge_weight(node_color_to_index(u, i, num_colors), node_color_to_index(v, i, num_colors), 2*A)

    return model, nodes, edges


def build_potts_model(dataset_dir, instance_name, A):
    instance_path, nodes, edges, num_colors = load_graph_coloring_problem(dataset_dir, instance_name)
    sorted_nodes = sorted(list(nodes))
    node_to_idx = {node: idx for idx, node in enumerate(sorted_nodes)}

    model = GraphColoringPottsModel(num_nodes=len(sorted_nodes), num_colors=num_colors)
    for u, v in edges:
        model.add_edge_weight(node_to_idx[u], node_to_idx[v], A)

    return model, nodes, edges


def generate_qubo_ir(model, output_file=None):
    lines = []

    for i in range(model.num_spin):
        lines.append(f"VP({i}) 2 +")

        if i in model.h:
            lines.append("1 Assign $")
            lines.append(f"-D(2) 0 {model.h[i]}")

        for j in range(model.num_spin):
            if i == j:
                continue
            key = tuple(sorted((i, j)))
            if key in model.J:
                lines.append(f"2 QUBO.Q({model.J[key]}) {j} $")

    output_text = '\n'.join(lines)

    if output_file:
        output_path = f"{output_file}_qubo.ggir"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"QUBO IR generated and saved to {output_path}")
    else:
        print(output_text)


def generate_ising_ir(model, output_file=None):
    lines = []
    for i in range(model.num_spin):
        lines.append(f"VP({i}) 2 +")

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
            lines.append("1 Assign $")
            lines.append(f"-D(2) 0 {2 * ising_h}")

        for j in range(model.num_spin):
            if i == j:
                continue
            key = tuple(sorted((i, j)))
            if key in model.J:
                ising_J = model.J[key] / 4
                lines.append(f"2 Potts({-2 * ising_J}) {j} $")

    output_text = '\n'.join(lines)
    if output_file:
        output_path = f"{output_file}_ising.ggir"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"Ising IR generated and saved to {output_path}")
    else:
        print(output_text)


def generate_potts_ir(model, output_file=None):
    lines = []
    adj = [[] for _ in range(model.num_nodes)]

    for (u, v), weight in model.J.items():
        adj[u].append((v, weight))
        adj[v].append((u, weight))

    for i in range(model.num_nodes):
        lines.append(f"VP({i}) {model.num_colors} +")
        for j, weight in sorted(adj[i], key=lambda x: x[0]):
            lines.append(f"2 Potts({weight}) {j} $") 

    output_text = '\n'.join(lines)
    if output_file:
        output_path = f"{output_file}_potts.ggir"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"Potts IR generated and saved to {output_path}")
    else:
        print(output_text)


def generate_potts_gl_ir(model, output_file=None):
    lines = []

    for (u, v), weight in sorted(model.J.items(), key=lambda item: item[0]):
        lines.append(f"2 Potts({weight}) {u} {v}")

    output_text = '\n'.join(lines)
    if output_file:
        output_path = f"{output_file}_gl.ggir"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"Potts GL IR generated and saved to {output_path}")
    else:
        print(output_text)


def generate_potts_mfc_ir(model, output_file=None):
    lines = []
    adj = [[] for _ in range(model.num_nodes)]

    for (u, v), weight in model.J.items():
        adj[u].append((v, weight))
        adj[v].append((u, weight))

    mfc_tokens = ' '.join([f"A{i}" for i in range(model.num_colors)])
    for i in range(model.num_nodes):
        lines.append(f"VP({i}) {model.num_colors} +")
        lines.append("1 MFC $")
        lines.append(f"-D({model.num_colors}) {mfc_tokens}")
        for j, weight in sorted(adj[i], key=lambda x: x[0]):
            lines.append(f"2 Potts({weight}) {j} $")

    output_text = '\n'.join(lines)
    if output_file:
        output_path = f"{output_file}_mfc.ggir"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"Potts+MFC IR (uncorrected) generated and saved to {output_path}")
    else:
        print(output_text)


def generate_potts_p_mfc_ir(model, output_file=None):
    lines = []
    adj = [[] for _ in range(model.num_nodes)]

    for (u, v), weight in model.J.items():
        adj[u].append((v, weight))
        adj[v].append((u, weight))

    mfc_tokens = ' '.join([f"A{i}" for i in range(model.num_colors)])
    for i in range(model.num_nodes):
        lines.append(f"VP({i}) {model.num_colors} +")
        lines.append("1 MFC $")
        lines.append(f"-D({model.num_colors}) {mfc_tokens}")
        lines.append(f"2 Potts(-1) {i} $")
        for j, weight in sorted(adj[i], key=lambda x: x[0]):
            lines.append(f"2 Potts({weight}) {j} $")

    output_text = '\n'.join(lines)
    if output_file:
        output_path = f"{output_file}_p_mfc.ggir"
        with open(output_path, 'w') as f:
            f.write(output_text)
        print(f"Potts+MFC IR (with correction) generated and saved to {output_path}")
    else:
        print(output_text)


# def generate_gg_matrix(model, nodes, edges, output_file=None):

#     lines = []
#     num_nodes = len(nodes)
#     sorted_nodes = sorted(list(nodes))
#     node_to_idx = {node: idx for idx, node in enumerate(sorted_nodes)}

#     # Create adjacency matrix
#     adj_matrix = [[0] * num_nodes for _ in range(num_nodes)]
#     for u, v in edges:
#         u_idx = node_to_idx[u]
#         v_idx = node_to_idx[v]
#         adj_matrix[u_idx][v_idx] = 1
#         adj_matrix[v_idx][u_idx] = 1

#     # Format as lines
#     for row in adj_matrix:
#         lines.append(' '.join(map(str, row)))


#     output_text = '\n'.join(lines) + '\n'
#     if output_file:
#         output_path = f"{output_file}.gg"
#         with open(output_path, 'w') as f:
#             f.write(output_text)
#         print(f"GG metadata saved to {output_path}")
#     else:
#         print(output_text)


def main():
    output_dir = sys.argv[1] if len(sys.argv) > 1 else None
    if not output_dir:
        print("\n(Use first argument to specify output directory)", file=sys.stderr)
        output_dir = "."

    dataset_dir = os.path.join(CURRENT_DIR, "../../app/COLOR")

    instance_name = sys.argv[2] if len(sys.argv) > 2 else None# DEFAULT_INSTANCES[0]
    # A = float(sys.argv[4]) if len(sys.argv) > 4 else 1.0
    # B = float(sys.argv[5]) if len(sys.argv) > 5 else 1.0

    os.makedirs(output_dir, exist_ok=True)
    output_prefix = os.path.splitext(instance_name)[0]
    output_file = os.path.join(output_dir, f"color_{output_prefix}")

    A=1
    B=ising_opt[output_prefix][1] / ising_opt[output_prefix][0]

    potts_model, _, _ = build_potts_model(dataset_dir, instance_name, A)
    print(potts_model)
    generate_potts_ir(model=potts_model, output_file=output_file)
    generate_potts_gl_ir(model=potts_model, output_file=output_file)
    generate_potts_mfc_ir(model=potts_model, output_file=output_file)
    generate_potts_p_mfc_ir(model=potts_model, output_file=output_file)

    model, nodes, edges = build_model(dataset_dir, instance_name, A, B, device='cpu')
    if model is None:
        print(f"Skipping instance '{instance_name}' due to excessive number of spins.")
        return
    print(model)
    # generate_gg_matrix(model=model, nodes=nodes, edges=edges, output_file=output_file)
    generate_qubo_ir(model=model, output_file=output_file)
    generate_ising_ir(model=model, output_file=output_file)


if __name__ == "__main__":
    main()
