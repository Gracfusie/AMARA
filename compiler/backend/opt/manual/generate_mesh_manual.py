#!/usr/bin/env python3
"""Generate manual coloring/partition files for mesh_n{n}_l{l}.

Usage:
    python3 generate_mesh_manual.py n l p

Rules:
1. Coloring uses checkerboard pattern.
2. p must be even, and partition count is p*p (split mesh into p by p blocks).
3. l does not affect generation logic; it only appears in output filenames.
"""

from __future__ import annotations

import argparse
from pathlib import Path


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Generate manual mesh coloring/partition files.")
    parser.add_argument("n", type=int, help="mesh side length")
    parser.add_argument("l", type=int, help="label count (used only in filename)")
    parser.add_argument("p", type=int, help="partition grid side length (must be even)")
    return parser.parse_args()


def generate_coloring(n: int, out_path: Path) -> None:
    lines: list[str] = ["2"]
    for row in range(n):
        for col in range(n):
            var_id = row * n + col
            color = (row + col) % 2
            lines.append(f"{var_id} {color}")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def generate_partition(n: int, p: int, out_path: Path) -> None:
    partition_num = p * p
    lines: list[str] = [str(partition_num)]

    for row in range(n):
        block_row = min((row * p) // n, p - 1)
        for col in range(n):
            var_id = row * n + col
            block_col = min((col * p) // n, p - 1)
            partition_id = block_row * p + block_col
            lines.append(f"{var_id} {partition_id}")

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    args = parse_args()

    n = args.n
    l = args.l
    p = args.p

    if n <= 0:
        raise ValueError("n must be a positive integer.")
    if p <= 0:
        raise ValueError("p must be a positive integer.")
    if p % 2 != 0:
        raise ValueError("p must be even.")

    manual_dir = Path(__file__).resolve().parent
    prefix = f"mesh_n{n}_l{l}"

    coloring_file = manual_dir / f"{prefix}_coloring.txt"
    partition_file = manual_dir / f"{prefix}_partition.txt"

    generate_coloring(n, coloring_file)
    generate_partition(n, p, partition_file)

    print(f"Generated: {coloring_file}")
    print(f"Generated: {partition_file}")


if __name__ == "__main__":
    main()
