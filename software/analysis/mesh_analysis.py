"""Utilities for mesh/mrfsm 2D state plot export in baseline runner."""

from pathlib import Path
import re
import numpy as np
import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt


def _strip_known_suffixes(stem: str) -> str:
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
    return stem


def _is_mesh_mode(input_path: str) -> bool:
    stem = _strip_known_suffixes(Path(input_path).stem.lower())
    return (
        stem.startswith('mesh_n')
        or '_mesh_n' in stem
        or stem.startswith('mrfsm_')
        or '_mrfsm_' in stem
    )


def _is_mrfsm_mode(input_path: str) -> bool:
    stem = _strip_known_suffixes(Path(input_path).stem.lower())
    return stem.startswith('mrfsm_') or '_mrfsm_' in stem


def _infer_mesh_shape_from_stem(input_path: str) -> tuple[int | None, int | None]:
    stem = _strip_known_suffixes(Path(input_path).stem.lower())
    match = re.search(r'(?:^|_)mesh_n(\d+)_l(\d+)(?:$|_)', stem)
    if match is None:
        return None, None
    return int(match.group(1)), int(match.group(2))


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


def _infer_grid_width_from_ggir(input_path: str) -> int | None:
    """Infer row-major grid width from pairwise neighbor index differences.

    For 4-neighbor row-major grids, |neighbor - current| contains {1, width}.
    We ignore 1 and use the smallest remaining positive delta as width.
    """
    path = Path(input_path)
    if not path.exists():
        return None

    current_var: int | None = None
    deltas_gt1: list[int] = []

    with path.open('r') as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue

            if line.startswith('VP('):
                m_vp = re.match(r'VP\((\d+)\)\s+\d+\s+[+*]', line)
                if m_vp is not None:
                    current_var = int(m_vp.group(1))
                continue

            if not line.endswith('$') or current_var is None:
                continue

            parts = line.split()
            if len(parts) < 4:
                continue

            try:
                arity = int(parts[0])
            except ValueError:
                continue

            if arity != 2:
                continue

            factor_name = parts[1]
            if not (
                factor_name.startswith('Potts')
                or factor_name == 'Lin'
                or factor_name == 'Quad'
            ):
                continue

            # Pairwise line format in this repo: "2 Potts(weight) <neighbor> $" or "2 Lin <neighbor> $" or "2 Quad <neighbor> $"
            try:
                neighbor = int(parts[2])
            except ValueError:
                continue

            delta = abs(neighbor - current_var)
            if delta > 1:
                deltas_gt1.append(delta)

    if not deltas_gt1:
        return None

    return min(deltas_gt1)


def setup_mesh_analysis(input_path: str, num_variables: int) -> dict | None:
    if not _is_mesh_mode(input_path):
        return None

    if _is_mrfsm_mode(input_path):
        grid_w = _infer_grid_width_from_ggir(input_path)
        if grid_w is None or grid_w <= 0:
            print("  [MRFSM] Warning: cannot infer grid width from GGIR, skip 2D analysis")
            return None
        if num_variables % grid_w != 0:
            print(
                f"  [MRFSM] Warning: num_variables={num_variables} is not divisible by inferred width={grid_w}, skip 2D analysis"
            )
            return None

        grid_h = num_variables // grid_w
        num_labels = _infer_num_labels_from_ggir(input_path)
        return {
            'n': None,
            'h': grid_h,
            'w': grid_w,
            'num_nodes': num_variables,
            'num_labels': num_labels,
            'mode': 'mrfsm',
        }

    n_from_name, labels_from_name = _infer_mesh_shape_from_stem(input_path)

    sq_n = int(round(np.sqrt(num_variables)))
    if sq_n * sq_n != num_variables:
        print("  [MESH] Warning: num_variables is not a perfect square, skip MESH analysis")
        return None

    n = sq_n
    if n_from_name is not None and n_from_name * n_from_name != num_variables:
        print(
            f"  [MESH] Warning: filename mesh_n={n_from_name} mismatches num_variables={num_variables}, use sqrt(num_variables)={sq_n}"
        )
    elif n_from_name is not None:
        n = n_from_name

    num_labels = labels_from_name
    if num_labels is None:
        num_labels = _infer_num_labels_from_ggir(input_path)

    return {
        'n': n,
        'h': n,
        'w': n,
        'num_nodes': num_variables,
        'num_labels': num_labels,
        'mode': 'mesh',
    }


def export_mesh_state_plot(
    state: np.ndarray,
    mesh_ctx: dict | None,
    output_path: str | Path,
    title: str | None = None,
) -> Path | None:
    if mesh_ctx is None:
        return None

    h = int(mesh_ctx.get('h', mesh_ctx.get('n')))
    w = int(mesh_ctx.get('w', mesh_ctx.get('n')))
    state_arr = np.asarray(state)
    if state_arr.size != h * w:
        print(
            f"  [MESH] Warning: state size={state_arr.size} mismatches expected h*w={h*w}, skip plot export"
        )
        return None

    grid = state_arr.reshape(h, w).astype(np.int64, copy=False)
    min_label = int(np.min(grid))
    max_label = int(np.max(grid))

    num_labels = mesh_ctx.get('num_labels')
    if num_labels is None or num_labels <= 0:
        num_labels = max_label + 1 if max_label >= 0 else (max_label - min_label + 1)

    cmap_levels = max(int(num_labels), 2)
    cmap = plt.get_cmap('gray', cmap_levels)
    vmin = -0.5 if min_label >= 0 else float(min_label) - 0.5
    vmax = max(float(max_label) + 0.5, float(num_labels) - 0.5)

    fig, ax = plt.subplots(figsize=(max(4.0, w * 0.18), max(4.0, h * 0.18)))
    try:
        im = ax.imshow(grid, cmap=cmap, vmin=vmin, vmax=vmax, interpolation='nearest', aspect='equal')
        mode = str(mesh_ctx.get('mode', 'mesh')).upper()
        ax.set_title(title or f"{mode} state ({h}x{w})")
        ax.set_xlabel('col')
        ax.set_ylabel('row')

        if max(h, w) <= 20:
            ax.set_xticks(np.arange(w))
            ax.set_yticks(np.arange(h))

        cbar = fig.colorbar(im, ax=ax)
        cbar.set_label('label')
        if num_labels <= 12 and min_label >= 0:
            cbar.set_ticks(np.arange(num_labels))

        out_path = Path(output_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_path, dpi=160, bbox_inches='tight')
    finally:
        plt.close(fig)

    return out_path
