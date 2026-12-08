"""Utilities for MaxCut-specific result analysis in RTL/baseline flows."""

from __future__ import annotations

from pathlib import Path
import re
import numpy as np


def _strip_known_suffixes(stem: str) -> str:
    for suffix in ("_p_mfc", "_mfc", "_ising", "_qubo", "_potts"):
        if stem.lower().endswith(suffix):
            return stem[: -len(suffix)]
    return stem


def _is_maxcut_mode(input_path: str) -> bool:
    stem = _strip_known_suffixes(Path(input_path).stem)
    stem_lower = stem.lower()
    return (
        stem_lower.startswith("maxcut")
        or "_maxcut" in stem_lower
        or re.match(r"^maxg\d+", stem_lower) is not None
    )


def _infer_maxcut_instance_name(input_path: str) -> str:
    stem = _strip_known_suffixes(Path(input_path).stem)
    stem_lower = stem.lower()
    if stem_lower.startswith("maxcut"):
        stem = re.sub(r"(?i)^maxcut[_-]?", "", stem)
    elif re.match(r"(?i)^maxg\d+", stem):
        stem = re.sub(r"(?i)^max", "", stem)

    # Partition-tagged model names such as G59-p16 should map to Gset instance G59.
    stem = re.sub(r"(?i)[-_]p\d+$", "", stem)

    # Fallback: pick canonical Gset token when extra tags exist.
    gset_match = re.search(r"(?i)g\d+", stem)
    if gset_match is not None:
        stem = gset_match.group(0).upper()

    return stem


def _resolve_gset_dir() -> Path:
    current = Path(__file__).resolve()
    for parent in [current.parent, *current.parents]:
        candidate = parent / "app" / "Gset"
        if candidate.exists() and candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent.parent / "app" / "Gset"


def _load_gset_edges(input_path: str) -> tuple[int, list[tuple[int, int, float]]] | None:
    inst_name = _infer_maxcut_instance_name(input_path)
    gset_dir = _resolve_gset_dir()

    candidates = [
        gset_dir / inst_name,
        gset_dir / inst_name.upper(),
        gset_dir / inst_name.lower(),
    ]
    inst_path = next((p for p in candidates if p.exists() and p.is_file()), None)
    if inst_path is None:
        return None

    with inst_path.open("r", encoding="utf-8") as f:
        header = f.readline().strip().split()
        if len(header) < 2:
            return None
        num_nodes = int(header[0])

        edges: list[tuple[int, int, float]] = []
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
            u = int(parts[0]) - 1
            v = int(parts[1]) - 1
            w = float(parts[2])
            if u == v:
                continue
            if u > v:
                u, v = v, u
            edges.append((u, v, w))

    # Keep a single entry per undirected edge.
    dedup = {(u, v): w for u, v, w in edges}
    packed = [(u, v, w) for (u, v), w in sorted(dedup.items())]
    return num_nodes, packed


def _analyze_maxcut_state(state: np.ndarray, maxcut_ctx: dict) -> dict:
    edges = maxcut_ctx["edges"]
    labels = (state.astype(np.int64, copy=False) > 0).astype(np.int8, copy=False)

    cut_edges = 0
    cut_weight = 0.0
    total_weight = 0.0
    for u, v, w in edges:
        total_weight += w
        if labels[u] != labels[v]:
            cut_edges += 1
            cut_weight += w

    part1 = int(labels.sum())
    part0 = int(labels.size - part1)
    return {
        "cut_edges": int(cut_edges),
        "same_edges": int(len(edges) - cut_edges),
        "total_edges": int(len(edges)),
        "cut_weight": float(cut_weight),
        "same_weight": float(total_weight - cut_weight),
        "total_weight": float(total_weight),
        "part_sizes": [part0, part1],
        "imbalance": int(abs(part0 - part1)),
    }


def _format_maxcut_analysis(analysis: dict) -> str:
    return (
        f"MAXCUT: cut_edges={analysis['cut_edges']}/{analysis['total_edges']}, "
        f"cut_weight={analysis['cut_weight']:.4f}/{analysis['total_weight']:.4f}, "
        f"part_sizes={analysis['part_sizes']}, imbalance={analysis['imbalance']}"
    )


def setup_maxcut_analysis(input_path: str, num_variables: int) -> dict | None:
    if not _is_maxcut_mode(input_path):
        return None

    loaded = _load_gset_edges(input_path)
    if loaded is None:
        print("  [MAXCUT] Warning: instance file not found in app/Gset, skip MAXCUT analysis")
        return None

    num_nodes, edges = loaded
    if num_nodes <= 0:
        print("  [MAXCUT] Warning: invalid node count, skip MAXCUT analysis")
        return None
    if num_variables != num_nodes:
        print(
            f"  [MAXCUT] Warning: variable/node count mismatch (ggir={num_variables}, gset={num_nodes}), "
            "skip MAXCUT analysis"
        )
        return None

    return {
        "num_nodes": num_nodes,
        "edges": edges,
    }


def print_maxcut_analysis(state: np.ndarray, maxcut_ctx: dict | None, indent: str = ""):
    if maxcut_ctx is None:
        return
    info = _analyze_maxcut_state(state, maxcut_ctx)
    print(f"{indent}{_format_maxcut_analysis(info)}")
