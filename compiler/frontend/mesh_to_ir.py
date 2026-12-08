#!/usr/bin/env python3
"""
Generate pure Ising/Potts mesh GGIR.

Model definition:
- N x N nodes
- node index: i * N + j (i, j in [0, N-1])
- 4-neighbor couplings (up/down/left/right)
- pairwise weight = 1
- label count = L (L=2 for Ising, L>2 for Potts)

Usage:
    python mesh_to_ir.py <N> <L> [output_dir]
"""

import os
import sys


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))


def node_index(i, j, n):
    return i * n + j


def four_neighbors(i, j, n):
    neighbors = []
    if i > 0:
        neighbors.append((i - 1, j))
    if i < n - 1:
        neighbors.append((i + 1, j))
    if j > 0:
        neighbors.append((i, j - 1))
    if j < n - 1:
        neighbors.append((i, j + 1))
    return neighbors


def generate_mesh_ggir(n, label_num):
    lines = []

    for i in range(n):
        for j in range(n):
            cur = node_index(i, j, n)
            lines.append(f"VP({cur}) {label_num} +")

            for ni, nj in four_neighbors(i, j, n):
                nbr = node_index(ni, nj, n)
                lines.append(f"2 Potts(1) {nbr} $")

    return "\n".join(lines)


def generate_mesh_gl_ggir(n, label_num):
    lines = []

    for i in range(n):
        for j in range(n):
            cur = node_index(i, j, n)
            if j + 1 < n:
                nbr = node_index(i, j + 1, n)
                lines.append(f"2 Potts(1) {cur} {nbr}")
            if i + 1 < n:
                nbr = node_index(i + 1, j, n)
                lines.append(f"2 Potts(1) {cur} {nbr}")

    return "\n".join(lines)


def parse_args(argv):
    if len(argv) < 3 or len(argv) > 4:
        print("Usage: python mesh_to_ir.py <N> <L> [output_dir]")
        sys.exit(1)

    try:
        n = int(argv[1])
        label_num = int(argv[2])
    except ValueError:
        print("Error: N and L must be integers")
        sys.exit(1)

    if n <= 0:
        print("Error: N must be > 0")
        sys.exit(1)
    if label_num < 2:
        print("Error: L must be >= 2 (L=2 Ising, L>2 Potts)")
        sys.exit(1)

    if len(argv) == 4:
        output_dir = argv[3]
    else:
        output_dir = os.path.join(CURRENT_DIR, "../frontend_gen")

    return n, label_num, output_dir


def main():
    n, label_num, output_dir = parse_args(sys.argv)

    os.makedirs(output_dir, exist_ok=True)
    output_file = os.path.join(output_dir, f"mesh_n{n}_l{label_num}.ggir")

    ggir_text = generate_mesh_ggir(n=n, label_num=label_num)
    with open(output_file, "w") as f:
        f.write(ggir_text)

    gl_output_file = os.path.join(output_dir, f"mesh_n{n}_l{label_num}_gl.ggir")
    gl_ggir_text = generate_mesh_gl_ggir(n=n, label_num=label_num)
    with open(gl_output_file, "w") as f:
        f.write(gl_ggir_text)

    num_nodes = n * n
    num_undirected_edges = 2 * n * (n - 1)
    print(f"Generated {output_file}")
    print(f"Generated {gl_output_file}")
    print(f"nodes={num_nodes}, undirected_edges={num_undirected_edges}, labels={label_num}")


if __name__ == "__main__":
    main()


