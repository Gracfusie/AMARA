"""Phase-only refinement shared by the AE compiler and the Fig. 16 backends."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from .color_map import _build_undirected_neighbors


def _solver():
    source = Path(__file__).with_suffix(".cpp")
    compiler = shutil.which("g++")
    if not compiler:
        raise RuntimeError("Selective recoloring requires g++ with C++17 support")
    compiler_id = subprocess.check_output([compiler, "--version"])
    key = hashlib.sha256(source.read_bytes() + os.fsencode(compiler) + compiler_id
                         + os.uname().machine.encode()).hexdigest()
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "amara" / "coloring"
    cache.mkdir(parents=True, exist_ok=True)
    executable = cache / key
    if not executable.exists():
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            built = Path(tmp) / "refine"
            subprocess.run([compiler, "-std=c++17", "-O3", source, "-o", built], check=True)
            os.replace(built, executable)
    return executable


def refine_selectively(variables, phases, blocks):
    if phases < 2:
        return phases
    neighbors = _build_undirected_neighbors(variables)
    data = [f"{len(variables)} {blocks}"]
    for v in variables:
        adjacent = sorted(neighbors[v.id])
        data.append(" ".join(map(str, (v.phase, v.partition, len(adjacent), *adjacent))))
    run = subprocess.run([_solver()], input="\n".join(data), stdout=subprocess.PIPE,
                         text=True, check=True)
    colors = list(map(int, run.stdout.split()))
    if len(colors) != len(variables) or min(colors) < 0 or max(colors) >= phases:
        raise ValueError("Invalid palette returned by selective recoloring")
    for v in variables:
        v.phase = colors[v.id]
    final = max(colors) + 1
    print(f"Selective recoloring assigned {final} colors (initial={phases}).")
    return final
