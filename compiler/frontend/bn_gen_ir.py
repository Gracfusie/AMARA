#!/usr/bin/env python3
"""
BN BIF -> GGIR/DataBin generator (Python translation of bn_gen_ir.cpp)

Usage:
  python3 frontend/bn_gen_ir.py <input.bif> <output_data.bin> <output.ggir>

GGIR format change for BN Data factors:
- Factor header uses Assign instead of Data(Dx)
- CPT data is attached on the following line:
  -D(<lut_depth>) <data0> <data1> ...
"""

from __future__ import annotations

import re
import struct
import sys
from dataclasses import dataclass, field

MAX_SHOWING_DATA = 20


@dataclass
class CPT:
    parents: list[int] = field(default_factory=list)
    expected_values: int = 0
    table: list[float] = field(default_factory=list)


@dataclass
class NetData:
    var_mapto_index: dict[str, int] = field(default_factory=dict)
    type_name_mapto_label: list[dict[str, int]] = field(default_factory=list)
    index_to_var: list[str] = field(default_factory=list)
    var_type_name: list[list[str]] = field(default_factory=list)
    prob_tables: list[CPT] = field(default_factory=list)
    childs: list[list[int]] = field(default_factory=list)


def bif_parser_read(filename: str) -> NetData:
    net = NetData()

    var_rg = re.compile(r"variable\s+(\w+)\s*\{\s*")
    label_rg = re.compile(r"[^,\s]+")
    prob_rg = re.compile(r"probability\s*\(\s*(\w+)\s*(\|\s*([\w, ]+))?\s*\)\s*\{\s*")
    type_rg = re.compile(r"type\s+discrete\s*\[\s*(\d+)\s*\]\s*\{([^}]*)\}\s*")
    tbl_simple_rg = re.compile(r"table\s*([\s\d\.eE,+-]+)")
    p_rg = re.compile(r"\w+")
    tbl_rg = re.compile(r"\(([^)]*)\)\s*([\d\.eE\s,+-]+)")
    num_rg = re.compile(r"[\d\.eE+-]+")

    var_idx = 0
    var_finished = False

    with open(filename, "r", encoding="utf-8") as fin:
        line_iter = iter(fin)

        for raw in line_iter:
            line = raw.rstrip("\n")

            vm = var_rg.search(line)
            if vm:
                var = vm.group(1)
                net.var_mapto_index[var] = var_idx
                net.index_to_var.append(var)
                print(f"Read variable: {var}", file=sys.stderr)

                type_found = False
                for traw in line_iter:
                    type_line = traw.rstrip("\n")
                    tm = type_rg.search(type_line)
                    if tm:
                        if type_found:
                            raise RuntimeError(f"Multiple type definitions for variable {var}")

                        label_num = int(tm.group(1))
                        label_str = tm.group(2)

                        labels: list[str] = []
                        name_to_label: dict[str, int] = {}
                        for label_idx, label_m in enumerate(label_rg.finditer(label_str)):
                            label_name = label_m.group(0)
                            labels.append(label_name)
                            name_to_label[label_name] = label_idx

                        if label_num != len(labels):
                            raise RuntimeError(
                                f"Type label count mismatch for {var}: expected {label_num}, got {len(labels)}"
                            )

                        net.var_type_name.append(labels)
                        net.type_name_mapto_label.append(name_to_label)
                        type_found = True
                    elif "}" in type_line:
                        if not type_found:
                            raise RuntimeError(f"No type definition found for variable {var}")
                        break

                var_idx += 1
                continue

            pm = prob_rg.search(line)
            if pm:
                var = pm.group(1)
                if not var_finished:
                    net.prob_tables = [CPT() for _ in range(len(net.index_to_var))]
                    net.childs = [[] for _ in range(len(net.index_to_var))]
                    var_finished = True

                v = net.var_mapto_index[var]
                cpt = CPT()

                if pm.group(3):
                    parents_str = pm.group(3)
                    for parent_m in p_rg.finditer(parents_str):
                        parent_name = parent_m.group(0)
                        parent_idx = net.var_mapto_index[parent_name]
                        cpt.parents.append(parent_idx)
                        net.childs[parent_idx].append(v)

                print(f"now parsing:{line}", file=sys.stderr)

                expected_values = len(net.var_type_name[v])
                for p in cpt.parents:
                    expected_values *= len(net.var_type_name[p])
                cpt.expected_values = expected_values
                cpt.table = [0.0] * expected_values

                if expected_values > 512:
                    print(
                        f"Warning: Large CPT detected for variable {var} with {expected_values} entries.",
                        file=sys.stderr,
                    )

                if not cpt.parents:
                    for d_raw in line_iter:
                        d_line = d_raw.rstrip("\n")
                        if "}" in d_line:
                            break
                        tm = tbl_simple_rg.search(d_line)
                        if not tm:
                            continue

                        nums = tm.group(1)
                        nidx = 0
                        for n_m in num_rg.finditer(nums):
                            if nidx >= expected_values:
                                break
                            cpt.table[nidx] = float(n_m.group(0))
                            nidx += 1
                else:
                    # GGIR Assign flattens tensors with shape (last_v_size, ..., first_v_size),
                    # so variable order is [v] + parents and the first variable (v) is fastest.
                    ordered_vars = [v] + cpt.parents
                    strides: dict[int, int] = {}
                    running_stride = 1
                    for var_id in ordered_vars:
                        strides[var_id] = running_stride
                        running_stride *= len(net.var_type_name[var_id])

                    if running_stride != expected_values:
                        raise RuntimeError(
                            f"Expected value volume mismatch for variable {var}: {running_stride} vs {expected_values}"
                        )

                    for d_raw in line_iter:
                        d_line = d_raw.rstrip("\n")
                        if "}" in d_line:
                            break

                        tm = tbl_rg.search(d_line)
                        if not tm:
                            continue

                        labels = tm.group(1)
                        nums = tm.group(2)

                        table_order = 0
                        calculated_index = 0
                        for label_m in label_rg.finditer(labels):
                            label_name = label_m.group(0)
                            if table_order >= len(cpt.parents):
                                break
                            pv = cpt.parents[table_order]
                            pv_l = net.type_name_mapto_label[pv][label_name]
                            calculated_index += pv_l * strides[pv]
                            table_order += 1

                        if table_order != len(cpt.parents):
                            raise RuntimeError(
                                f"Parent label count mismatch while parsing CPT of variable {var}"
                            )

                        alternative_label_index = 0
                        for n_m in num_rg.finditer(nums):
                            final_index = calculated_index + alternative_label_index * strides[v]
                            if final_index >= expected_values:
                                raise RuntimeError(
                                    f"Calculated table index out of range for variable {var}: {final_index}"
                                )
                            cpt.table[final_index] = float(n_m.group(0))
                            alternative_label_index += 1

                net.prob_tables[v] = cpt

    return net


def _emit_assign_factor_line(degree: int, arg_tokens: list[str]) -> str:
    return f"{degree} Assign {' '.join(arg_tokens)}"


def _emit_data_line(values: list[float]) -> str:
    value_tokens = " ".join(str(v) for v in values)
    return f"-D({len(values)}) {value_tokens}"


def write_outputs(net: NetData, output_databin: str, output_ggir: str) -> None:
    # with open(output_databin, "wb") as dout, open(output_ggir, "w", encoding="utf-8") as fout:
    with open(output_ggir, "w", encoding="utf-8") as fout:
        for vid in range(len(net.index_to_var)):
            fout.write(f"VP({vid}) {len(net.var_type_name[vid])} *\n")

            self_cpt = net.prob_tables[vid]
            self_degree = len(self_cpt.parents) + 1
            self_args = ["$"] + [str(p) for p in self_cpt.parents]
            fout.write(_emit_assign_factor_line(self_degree, self_args) + "\n")
            fout.write(_emit_data_line(self_cpt.table) + "\n")

            for child_vid in net.childs[vid]:
                child_cpt = net.prob_tables[child_vid]
                child_degree = len(child_cpt.parents) + 1
                child_args = [str(child_vid)]
                for cp in child_cpt.parents:
                    child_args.append("$" if cp == vid else str(cp))

                fout.write(_emit_assign_factor_line(child_degree, child_args) + "\n")
                fout.write(_emit_data_line(child_cpt.table) + "\n")

        # print("# Data Preview #", file=sys.stderr)
        # for vid in range(len(net.index_to_var)):
        #     table = net.prob_tables[vid].table
        #     print(f"D{vid}: ", file=sys.stderr)
        #     # for val in table:
        #     #     dout.write(struct.pack("d", val))
        #     if len(table) > MAX_SHOWING_DATA:
        #         print(f"... (total {len(table)} entries)", file=sys.stderr)
        #     print("", file=sys.stderr)


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(f"Usage: {argv[0]} <input BIF> <output GGIR>", file=sys.stderr)
        return 1

    input_bif = argv[1]
    # output_databin = argv[2]
    output_ggir = argv[2]

    print(f"Reading BIF from: {input_bif}", file=sys.stderr)
    net = bif_parser_read(input_bif)
    print("BIF parsed successfully.", file=sys.stderr)

    write_outputs(net, None, output_ggir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
