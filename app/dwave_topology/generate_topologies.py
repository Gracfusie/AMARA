#!/usr/bin/env python3
"""Generate Pegasus and Zephyr topologies using dwave-networkx."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import dwave_networkx as dnx
import networkx as nx


def summarize_graph(graph: nx.Graph, family: str, parameter_m: int) -> dict:
    return {
        "family": family,
        "m": parameter_m,
        "nodes": graph.number_of_nodes(),
        "edges": graph.number_of_edges(),
        "is_connected": nx.is_connected(graph),
        "components": nx.number_connected_components(graph),
        "degree_min": min(dict(graph.degree()).values()),
        "degree_max": max(dict(graph.degree()).values()),
        "degree_avg": (2.0 * graph.number_of_edges()) / graph.number_of_nodes(),
    }


def export_graph(graph: nx.Graph, family: str, output_dir: Path) -> dict:
    edge_list_path = output_dir / f"{family}_edgelist.txt"
    nx.write_edgelist(graph, edge_list_path, data=False)
    return {"edge_list": str(edge_list_path)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pegasus-m", type=int, default=4, help="Pegasus size parameter m")
    parser.add_argument("--zephyr-m", type=int, default=4, help="Zephyr size parameter m")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("software/analysis/dwave_topology/out"),
        help="Output directory",
    )
    args = parser.parse_args()

    args.output_dir.mkdir(parents=True, exist_ok=True)

    pegasus = dnx.pegasus_graph(args.pegasus_m)
    zephyr = dnx.zephyr_graph(args.zephyr_m)

    summary = {
        "pegasus": summarize_graph(pegasus, "pegasus", args.pegasus_m),
        "zephyr": summarize_graph(zephyr, "zephyr", args.zephyr_m),
    }

    summary["pegasus"].update(export_graph(pegasus, "pegasus", args.output_dir))
    summary["zephyr"].update(export_graph(zephyr, "zephyr", args.output_dir))

    summary_path = args.output_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps(summary, indent=2))
    print(f"\nWrote summary: {summary_path}")


if __name__ == "__main__":
    main()
