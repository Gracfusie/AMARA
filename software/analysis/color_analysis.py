"""Utilities for graph-coloring result analysis in baseline runner."""

from pathlib import Path
import re
import numpy as np


def _is_color_mode(input_path: str) -> bool:
    stem = Path(input_path).stem.lower()
    if stem.endswith('_p_mfc'):
        stem = stem[:-6]
    if stem.endswith('_mfc'):
        stem = stem[:-4]
    if stem.endswith('_ising'):
        stem = stem[:-6]
    elif stem.endswith('_qubo'):
        stem = stem[:-5]
    elif stem.endswith('_potts'):
        stem = stem[:-6]
    return stem.startswith('color_') or '_color' in stem


def _infer_color_instance_stem(input_path: str) -> str:
    stem = Path(input_path).stem
    if stem.endswith('_p_mfc'):
        stem = stem[:-6]
    if stem.endswith('_mfc'):
        stem = stem[:-4]
    if stem.endswith('_ising'):
        stem = stem[:-6]
    elif stem.endswith('_qubo'):
        stem = stem[:-5]
    elif stem.endswith('_potts'):
        stem = stem[:-6]
    if stem.startswith('color_'):
        stem = stem[6:]
    return stem


def _resolve_color_dir() -> Path:
    current = Path(__file__).resolve()
    for parent in [current.parent, *current.parents]:
        candidate = parent / 'app' / 'COLOR'
        if candidate.exists() and candidate.is_dir():
            return candidate
    return Path(__file__).resolve().parent.parent / 'app' / 'COLOR'


def _load_color_edges(input_path: str) -> tuple[list[tuple[int, int]], int] | None:
    inst_stem = _infer_color_instance_stem(input_path)
    color_dir = _resolve_color_dir()

    candidates = [color_dir / inst_stem]
    if not inst_stem.endswith('.col'):
        candidates.append(color_dir / f"{inst_stem}.col")

    inst_path = next((p for p in candidates if p.exists()), None)
    if inst_path is None:
        return None

    edges: list[tuple[int, int]] = []
    max_node = 0
    with inst_path.open('r') as f:
        for raw in f:
            line = raw.strip()
            if not line or line.startswith('c'):
                continue
            if line.startswith('p'):
                parts = line.split()
                if len(parts) >= 3:
                    try:
                        max_node = max(max_node, int(parts[2]))
                    except ValueError:
                        pass
                continue
            if not line.startswith('e'):
                continue
            parts = line.split()
            if len(parts) < 3:
                continue
            u = int(parts[1]) - 1
            v = int(parts[2]) - 1
            max_node = max(max_node, u + 1, v + 1)
            if u != v:
                edges.append((u, v) if u < v else (v, u))

    edges = sorted(set(edges))
    return edges, max_node


def _infer_num_labels_from_ggir(input_path: str) -> int | None:
    path = Path(input_path)
    if not path.exists():
        return None
    with path.open('r') as f:
        for raw in f:
            line = raw.strip()
            if not line.startswith('VP('):
                continue
            match = re.match(r'VP\(\d+\)\s+(\d+)\s+[+*]', line)
            if match:
                return int(match.group(1))
            return None
    return None


def _analyze_color_state(state: np.ndarray, color_ctx: dict) -> dict:
    num_nodes = color_ctx['num_nodes']
    edges = color_ctx['edges']
    encoding = color_ctx.get('encoding', 'onehot')

    if encoding == 'potts_label':
        labels = state.astype(np.int64, copy=False)
        num_colors = color_ctx.get('num_colors')
        if num_colors is None:
            num_colors = int(labels.max()) + 1 if labels.size else 0
        color_sizes = np.bincount(labels, minlength=num_colors).tolist()
        edge_violations = sum(int(labels[u] == labels[v]) for u, v in edges)
        return {
            'edge_violations': int(edge_violations),
            'invalid_nodes': 0,
            'color_sizes': color_sizes,
        }

    num_colors = color_ctx['num_colors']
    grid = state.reshape(num_nodes, num_colors)
    binary_grid = grid > 0

    edge_violations = sum(int(np.any(binary_grid[u] & binary_grid[v])) for u, v in edges)
    per_node_active = binary_grid.sum(axis=1)
    invalid_nodes = int(np.sum(per_node_active != 1))
    valid_mask = per_node_active == 1
    if np.any(valid_mask):
        valid_labels = np.argmax(binary_grid[valid_mask], axis=1)
        color_sizes = np.bincount(valid_labels, minlength=num_colors).tolist()
    else:
        color_sizes = [0] * num_colors

    return {
        'edge_violations': int(edge_violations),
        'invalid_nodes': invalid_nodes,
        'color_sizes': color_sizes,
    }


def _format_color_analysis(analysis: dict) -> str:
    return (
        f"COLOR: edge_viol={analysis['edge_violations']}, "
        f"invalid_nodes={analysis['invalid_nodes']}, "
        f"color_sizes={analysis['color_sizes']}"
    )


def setup_color_analysis(input_path: str, num_variables: int) -> dict | None:
    if not _is_color_mode(input_path):
        return None

    loaded = _load_color_edges(input_path)
    if loaded is None:
        print("  [COLOR] Warning: instance file not found in app/COLOR, skip COLOR analysis")
        return None

    edges, num_nodes = loaded
    if num_nodes <= 0:
        print("  [COLOR] Warning: invalid node count, skip COLOR analysis")
        return None

    if num_variables == num_nodes:
        return {
            'edges': edges,
            'num_nodes': num_nodes,
            'num_colors': _infer_num_labels_from_ggir(input_path),
            'encoding': 'potts_label',
        }

    if num_variables % num_nodes != 0:
        print("  [COLOR] Warning: cannot infer #colors from num_variables, skip COLOR analysis")
        return None

    return {
        'edges': edges,
        'num_nodes': num_nodes,
        'num_colors': num_variables // num_nodes,
        'encoding': 'onehot',
    }


def get_color_edge_violations(state: np.ndarray, color_ctx: dict | None) -> int | None:
    if color_ctx is None:
        return None
    return _analyze_color_state(state, color_ctx)['edge_violations']


def print_color_analysis(state: np.ndarray, color_ctx: dict | None, indent: str = ""):
    if color_ctx is None:
        return
    color_info = _analyze_color_state(state, color_ctx)
    print(f"{indent}{_format_color_analysis(color_info)}")
