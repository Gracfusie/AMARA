"""Utilities for TSP-specific result analysis in baseline runner."""

from pathlib import Path
import re
import numpy as np
import networkx as nx


def _is_tsp_mode(input_path: str) -> bool:
    p = Path(input_path)
    stem = p.stem.lower()
    if stem.endswith('_ising'):
        stem = stem[:-6]
    elif stem.endswith('_qubo'):
        stem = stem[:-5]
    return stem.startswith('tsp') or '_tsp' in stem


def _infer_tsp_base_path(input_path: str) -> Path:
    p = Path(input_path)
    stem = p.stem
    if stem.endswith('_ising'):
        stem = stem[:-6]
    elif stem.endswith('_qubo'):
        stem = stem[:-5]
    return p.with_name(stem)


def _load_tsp_cost_matrix(input_path: str, n: int) -> np.ndarray | None:
    base = _infer_tsp_base_path(input_path)
    gg_path = base.with_suffix('.gg')
    if not gg_path.exists():
        return None

    text = gg_path.read_text()
    nums = re.findall(r'[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?', text)
    if len(nums) < n * n:
        return None

    vals = np.array([float(x) for x in nums[: n * n]], dtype=np.float64)
    return vals.reshape(n, n)


def _analyze_tsp_state(state: np.ndarray, cost_mat: np.ndarray) -> dict:
    n = cost_mat.shape[0]
    grid = state.reshape(n, n)

    row_sums = grid.sum(axis=1)
    col_sums = grid.sum(axis=0)
    row_violation_l1 = int(np.abs(row_sums - 1).sum())
    col_violation_l1 = int(np.abs(col_sums - 1).sum())
    violated_rows = int(np.sum(row_sums != 1))
    violated_cols = int(np.sum(col_sums != 1))

    cost = 0.0
    for u in range(n):
        for v in range(u + 1, n):
            w = float(cost_mat[u, v])
            if w == 0:
                continue
            for t in range(n):
                t1 = (t + 1) % n
                cost += w * (grid[u, t] * grid[v, t1] + grid[v, t] * grid[u, t1])

    return {
        'cost': float(cost),
        'active_ones': int(grid.sum()),
        'violated_rows': violated_rows,
        'violated_cols': violated_cols,
        'row_violation_l1': row_violation_l1,
        'col_violation_l1': col_violation_l1,
    }


def _christofides_cost(cost_mat: np.ndarray) -> float | None:
    n = cost_mat.shape[0]
    g = nx.Graph()
    g.add_nodes_from(range(n))
    for i in range(n):
        for j in range(i + 1, n):
            g.add_edge(i, j, weight=float(cost_mat[i, j]))

    try:
        path = nx.approximation.christofides(g, weight='weight')
    except Exception:
        return None

    return float(sum(g[u][v]['weight'] for u, v in nx.utils.pairwise(path)))


def _format_tsp_analysis(analysis: dict) -> str:
    return (
        f"TSP: cost={analysis['cost']:.4f}, "
        f"active_ones={analysis['active_ones']}, "
        f"row_viol={analysis['violated_rows']} (L1={analysis['row_violation_l1']}), "
        f"col_viol={analysis['violated_cols']} (L1={analysis['col_violation_l1']})"
    )


def setup_tsp_analysis(input_path: str, num_variables: int) -> dict | None:
    """Initialize TSP analysis context from GGIR filename and companion .gg matrix."""
    if not _is_tsp_mode(input_path):
        return None

    n = int(round(np.sqrt(num_variables)))
    if n * n != num_variables:
        print("  [TSP] Warning: num_variables is not a square number, skip TSP analysis")
        return None

    tsp_cost_mat = _load_tsp_cost_matrix(input_path, n)
    if tsp_cost_mat is None:
        print("  [TSP] Warning: .gg cost matrix not found or invalid, skip TSP analysis")
        return None

    return {
        'cost_mat': tsp_cost_mat,
        'christofides_cost': _christofides_cost(tsp_cost_mat),
    }


def get_tsp_state_cost(state: np.ndarray, tsp_ctx: dict | None) -> float | None:
    if tsp_ctx is None:
        return None
    return _analyze_tsp_state(state, tsp_ctx['cost_mat'])['cost']


def get_christofides_cost(tsp_ctx: dict | None) -> float | None:
    if tsp_ctx is None:
        return None
    return tsp_ctx.get('christofides_cost')


def print_tsp_analysis(state: np.ndarray, tsp_ctx: dict | None, indent: str = ""):
    """Print TSP cost/constraint analysis if TSP analysis is enabled."""
    if tsp_ctx is None:
        return
    tsp_info = _analyze_tsp_state(state, tsp_ctx['cost_mat'])
    print(f"{indent}{_format_tsp_analysis(tsp_info)}")
