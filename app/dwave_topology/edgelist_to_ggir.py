#!/usr/bin/env python3
"""Convert an undirected edge list to GGIR with Potts(2) pairwise factors."""

from __future__ import annotations

import argparse
from collections import defaultdict
from pathlib import Path


def parse_edgelist(edgelist_path: Path) -> tuple[set[int], list[tuple[int, int]]]:
    nodes: set[int] = set()
    edges: list[tuple[int, int]] = []

    for lineno, raw in enumerate(edgelist_path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue

        parts = line.split()
        if len(parts) < 2:
            raise ValueError(f"Invalid edge format at {edgelist_path}:{lineno}: '{line}'")

        u = int(parts[0])
        v = int(parts[1])
        if u == v:
            continue

        a, b = (u, v) if u < v else (v, u)
        edges.append((a, b))
        nodes.add(a)
        nodes.add(b)

    edges = sorted(set(edges))
    return nodes, edges


def build_adjacency(nodes: set[int], edges: list[tuple[int, int]]) -> dict[int, list[int]]:
    adj: dict[int, list[int]] = defaultdict(list)
    for u, v in edges:
        adj[u].append(v)
        adj[v].append(u)

    for node in nodes:
        adj.setdefault(node, [])

    for node in adj:
        adj[node].sort()

    return dict(adj)


def build_reindex(nodes: set[int]) -> tuple[dict[int, int], dict[int, int]]:
    sorted_nodes = sorted(nodes)
    old_to_new = {old: new for new, old in enumerate(sorted_nodes)}
    new_to_old = {new: old for old, new in old_to_new.items()}
    return old_to_new, new_to_old


def to_ggir(nodes: set[int], edges: list[tuple[int, int]], potts_weight: float) -> tuple[str, dict[int, int], dict[int, int]]:
    if not nodes:
        return "", {}, {}

    old_to_new, new_to_old = build_reindex(nodes)
    reindexed_edges = [(old_to_new[u], old_to_new[v]) for u, v in edges]

    reindexed_nodes = set(old_to_new.values())
    adj = build_adjacency(reindexed_nodes, reindexed_edges)
    lines: list[str] = []

    for node in sorted(reindexed_nodes):
        lines.append(f"VP({node}) 2 +")
        for nbr in adj[node]:
            lines.append(f"2 Potts({potts_weight:g}) {nbr} $")

    return "\n".join(lines) + "\n", old_to_new, new_to_old


def convert_file(input_path: Path, output_path: Path, potts_weight: float) -> tuple[int, int, Path]:
    nodes, edges = parse_edgelist(input_path)
    ggir_text, old_to_new, new_to_old = to_ggir(nodes, edges, potts_weight)
    output_path.write_text(ggir_text, encoding="utf-8")

    mapping_path = output_path.with_name(f"{output_path.stem}_node_map.txt")
    mapping_lines = ["# new_id old_id"]
    for new_id in sorted(new_to_old):
        mapping_lines.append(f"{new_id} {new_to_old[new_id]}")
    mapping_path.write_text("\n".join(mapping_lines) + "\n", encoding="utf-8")

    return len(nodes), len(edges), mapping_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inputs", nargs="+", type=Path, help="Input edge list files")
    parser.add_argument("--output-dir", type=Path, default=None, help="Output directory")
    parser.add_argument("--weight", type=float, default=2.0, help="Potts weight")
    args = parser.parse_args()

    for input_path in args.inputs:
        if not input_path.exists():
            raise FileNotFoundError(f"Input not found: {input_path}")

        out_dir = args.output_dir if args.output_dir is not None else input_path.parent
        out_dir.mkdir(parents=True, exist_ok=True)
        output_path = out_dir / f"{input_path.stem}.ggir"

        n_nodes, n_edges, mapping_path = convert_file(input_path, output_path, args.weight)
        print(
            f"{input_path} -> {output_path} "
            f"(nodes={n_nodes}, edges={n_edges}, potts={args.weight:g}, map={mapping_path})"
        )


if __name__ == "__main__":
    main()
