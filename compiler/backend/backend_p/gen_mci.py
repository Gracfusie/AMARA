from __future__ import annotations

import os
import random
import shutil
import sys
import tempfile
import re
import time

from .color_map import (
    DSATUR_coloring,
    refine_broadcast_coloring,
    balanced_satur_coloring_after_partition,
    kahypar_partitioning,
    detailed_balanced_LDG_partitioning,
    detailed_balanced_partitioning,
    detailed_mapping,
    estimate_ways_num,
    global_dependency_set,
    greedy_coloring,
    hash_partitioning,
    manual_coloring,
    manual_mapping,
    metis_partitioning,
    prepare_dep_graph,
    profile_coloring,
    profile_partitioning,
    welsh_powell_coloring,
)
from .generate import generate_instructions, output_machine_code, output_only_gl_factor_machine_code, packs_load_bit_data
from .ggir_parse import parseGGIRfile, parseFactorFunction, parseGlobalFactorGGIRfile, read_datafile
from .mci_struct import blocks, config_map, str_config_map, datamem_content, read_from_config, variables
from .tmp_to_hex import convert_tmp_to_hex


def _factor_value_bounds(func, host_var) -> tuple[float, float]:
    if func.type.name == "Data":
        data_id = func.data_id
        if data_id < 0 or data_id >= len(datamem_content):
            raise RuntimeError(f"Data factor references invalid data id D{data_id}")
        payload = datamem_content[data_id].data
        if len(payload) == 0:
            raise RuntimeError(f"Data factor D{data_id} has empty payload; cannot estimate bounds")
        return min(payload), max(payload)

    if func.type.name == "Potts":
        w = func.factor_param
        if len(func.args) != 1:
            raise RuntimeError(f"Potts factor on VP({host_var.id}) expects one arg, got {len(func.args)}")
        return min(0.0, w), max(0.0, w)

    if func.type.name == "QuboQ":
        w = func.factor_param
        return min(0.0, w), max(0.0, w)

    if func.type.name == "CNF":
        # CNF contributes an unsat-indicator term in {0, 1}.
        return 0.0, 1.0

    if func.type.name in ("Lin", "Quad"):
        if len(func.args) != 1:
            raise RuntimeError(f"{func.type.name} factor on VP({host_var.id}) expects one arg, got {len(func.args)}")
        dep = variables[func.args[0]]
        delta_max = max(host_var.num_labels - 1, dep.num_labels - 1)
        if delta_max < 0:
            delta_max = 0

        base_hi = float(delta_max)
        if func.type.name == "Quad":
            base_hi = float(delta_max * delta_max)

        w = func.factor_param
        if w >= 0.0:
            return 0.0, w * base_hi
        else:
            return w * base_hi, 0.0

    raise RuntimeError(f"Unsupported factor type for precision estimation: {func.type}")


def _estimate_vp_range_maxima(var) -> tuple[float, float, float]:
    prefix_lo = 0.0
    prefix_hi = 0.0
    sequential_peak_max = 0.0
    separated_neg = 0.0
    separated_pos = 0.0

    for func in var.functions:
        lo, hi = _factor_value_bounds(func, var)
        prefix_lo += lo
        prefix_hi += hi
        sequential_peak_max = max(sequential_peak_max, prefix_hi)
        separated_neg += min(lo, 0.0)
        separated_pos += max(hi, 0.0)

    final_max = prefix_hi
    signed_separated_max = max(abs(separated_neg), abs(separated_pos))
    return final_max, sequential_peak_max, signed_separated_max


def _write_precision_estimation_report(out_dir: str) -> str:
    report_path = os.path.join(out_dir, "precision_estimation.log")

    with open(report_path, "w", encoding="utf-8") as stream:
        stream.write("# Precision Estimation (per-VP maxima and global maxima)\n")
        stream.write("# final_max: sum of factor upper bounds\n")
        stream.write("# sequential_peak_max: maximum prefix upper bound while accumulating factors in order\n")
        stream.write("# signed_separated_max: max magnitude after separating positive and negative contributions\n\n")

        global_final_max = 0.0
        global_sequential_peak_max = 0.0
        global_signed_separated_max = 0.0

        for var in variables:
            final_max, sequential_peak_max, signed_separated_max = _estimate_vp_range_maxima(var)
            global_final_max = max(global_final_max, final_max)
            global_sequential_peak_max = max(global_sequential_peak_max, sequential_peak_max)
            global_signed_separated_max = max(global_signed_separated_max, signed_separated_max)

            stream.write(
                f"VP({var.id}) final_max={final_max:.10g} "
                f"sequential_peak_max={sequential_peak_max:.10g} "
                f"signed_separated_max={signed_separated_max:.10g}\n"
            )

        stream.write("\n# Global Max Over VPs\n")
        stream.write(f"final_max_over_vps: {global_final_max:.10g}\n")
        stream.write(f"sequential_peak_max_over_vps: {global_sequential_peak_max:.10g}\n")
        stream.write(f"signed_separated_max_over_vps: {global_signed_separated_max:.10g}\n")

    return report_path


def _rewrite_label_init_seed(src: str, dst: str, seed: int) -> None:
    if not os.path.isfile(src):
        raise FileNotFoundError(f"label_init file not found: {src}")

    with open(src, "r", encoding="utf-8") as stream:
        lines = stream.read().splitlines()

    replaced = False
    out_lines: list[str] = []
    for line in lines:
        if line.startswith("LABEL_INIT_SEED "):
            out_lines.append(f"LABEL_INIT_SEED {seed}")
            replaced = True
        else:
            out_lines.append(line)

    if not replaced:
        raise RuntimeError(f"LABEL_INIT_SEED not found in: {src}")

    with open(dst, "w", encoding="utf-8") as stream:
        stream.write("\n".join(out_lines) + "\n")


def _copy_backend_tmp_files(src_backend_dir: str, dst_backend_dir: str) -> None:
    os.makedirs(dst_backend_dir, exist_ok=True)
    for name in ("data_mem.tmp", "instruction_mem.tmp", "dtt_mem.tmp", "metadata.tmp"):
        src = os.path.join(src_backend_dir, name)
        if not os.path.isfile(src):
            raise FileNotFoundError(f"missing backend tmp file: {src}")
        shutil.copy2(src, os.path.join(dst_backend_dir, name))


def _convert_hex_outputs(out_dir: str, hex_out_dir: str) -> None:
    multi_init = int(config_map.get("MULTI_INIT", 0))
    if multi_init != 1:
        convert_tmp_to_hex(out_dir, hex_out_dir)
        return

    sample_count = 10
    suffix_width = max(2, len(str(sample_count - 1)))
    label_init_src = os.path.join(out_dir, "label_init.tmp")
    rng = random.SystemRandom()
    seed_set: set[int] = set()
    while len(seed_set) < sample_count:
        seed_set.add(rng.randrange(1, 2**31))
    random_seeds = list(seed_set)

    print(f"[MULTI_INIT] enabled: samples={sample_count}, random seeds")

    for sample_idx in range(sample_count):
        seed = random_seeds[sample_idx]
        case_dir = f"{hex_out_dir}_seed{sample_idx:0{suffix_width}d}"
        with tempfile.TemporaryDirectory(prefix="gen_mci_multi_init_") as tmp_root:
            tmp_backend_dir = os.path.join(tmp_root, "backend_tmp")
            _copy_backend_tmp_files(out_dir, tmp_backend_dir)
            _rewrite_label_init_seed(label_init_src, os.path.join(tmp_backend_dir, "label_init.tmp"), seed)
            convert_tmp_to_hex(tmp_backend_dir, case_dir)
        print(f"[MULTI_INIT] sample={sample_idx:0{suffix_width}d} seed={seed} -> {case_dir}")


def _print_compile_time(compile_time_sec: float) -> None:
    print(f"[BACKEND] compile time: {compile_time_sec:.6f} s")


def _print_stage_time(stage_name: str, elapsed_sec: float) -> None:
    print(f"[BACKEND] {stage_name}: {elapsed_sec:.6f} s")


def _parse_cli(argv: list[str]) -> tuple[str, str | None, str, str, str | None, bool, str | None, int | None]:
    only_gl = False
    gl_ir: str | None = None
    partition_count_override: int | None = None
    positional: list[str] = [argv[0]]

    i = 1
    while i < len(argv):
        token = argv[i]
        if token == "--only-gl":
            only_gl = True
            i += 1
            continue
        if token == "--gl-ir":
            if i + 1 >= len(argv):
                raise RuntimeError("Missing value for --gl-ir")
            gl_ir = argv[i + 1]
            i += 2
            continue
        if token.startswith("--gl-ir="):
            gl_ir = token.split("=", 1)[1]
            i += 1
            continue
        if token == "--partition-count":
            if i + 1 >= len(argv):
                raise RuntimeError("Missing value for --partition-count")
            try:
                partition_count_override = int(argv[i + 1])
            except ValueError as exc:
                raise RuntimeError(f"Invalid --partition-count value: {argv[i + 1]}") from exc
            i += 2
            continue
        if token.startswith("--partition-count="):
            raw_value = token.split("=", 1)[1]
            if raw_value == "":
                raise RuntimeError("Missing value for --partition-count")
            try:
                partition_count_override = int(raw_value)
            except ValueError as exc:
                raise RuntimeError(f"Invalid --partition-count value: {raw_value}") from exc
            i += 1
            continue
        positional.append(token)
        i += 1

    if len(positional) < 4:
        raise RuntimeError(
            f"Usage:\n"
            f"  {argv[0]} [--only-gl --gl-ir <path>] [--partition-count <N>] <IR file> <Data file> <Out Directory> <Config> [Hex Directory]  # legacy\n"
            f"  {argv[0]} [--only-gl --gl-ir <path>] [--partition-count <N>] <IR file> <Out Directory> <Config> [Hex Directory]              # inline-data GGIR"
        )

    if len(positional) == 4:
        ir_file = positional[1]
        data_file = None
        out_dir = positional[2]
        config_file = positional[3]
        hex_out_dir = None
        return ir_file, data_file, out_dir, config_file, hex_out_dir, only_gl, gl_ir, partition_count_override

    if len(positional) == 5:
        ir_file = positional[1]
        if os.path.isfile(positional[3]) and not os.path.isfile(positional[4]):
            data_file = None
            out_dir = positional[2]
            config_file = positional[3]
            hex_out_dir = positional[4]
        else:
            data_file = positional[2]
            out_dir = positional[3]
            config_file = positional[4]
            hex_out_dir = None
        return ir_file, data_file, out_dir, config_file, hex_out_dir, only_gl, gl_ir, partition_count_override

    ir_file = positional[1]
    data_file = positional[2]
    out_dir = positional[3]
    config_file = positional[4]
    hex_out_dir = positional[5] if len(positional) > 5 else None
    return ir_file, data_file, out_dir, config_file, hex_out_dir, only_gl, gl_ir, partition_count_override


def _needs_external_data(datamem) -> bool:
    for dmv in datamem:
        if len(dmv.data) > 0 and (not dmv.inline_data):
            return True
    return False


def _split_factor_spec(type_token: str) -> tuple[str, str | None]:
    match = re.match(r"^([A-Za-z0-9_.]+)(?:\((.*)\))?$", type_token)
    if not match:
        return type_token, None
    return match.group(1), match.group(2)


def _parse_factor_line_with_host(line: str, host_var_id: int):
    tokens = line.split()
    num_args = int(tokens[0])
    type_token = tokens[1]
    arg_tokens = tokens[2 : 2 + num_args]

    if len(arg_tokens) != num_args:
        raise RuntimeError(f"Invalid global factor line: '{line}'")

    rebuilt_tokens = [str(num_args), type_token]
    replaced = False
    for arg_token in arg_tokens:
        if int(arg_token) == host_var_id and not replaced:
            rebuilt_tokens.append("$")
            replaced = True
        else:
            rebuilt_tokens.append(arg_token)
    if not replaced:
        raise RuntimeError(f"Chosen host var {host_var_id} not found in global factor line: '{line}'")

    return " ".join(rebuilt_tokens)


def _choose_only_gl_host(variables, factor_vars: list[int], rng: random.Random) -> int:
    partition_to_vars: dict[int, list[int]] = {}
    for var_id in factor_vars:
        p = variables[var_id].partition
        if p not in partition_to_vars:
            partition_to_vars[p] = []
        partition_to_vars[p].append(var_id)

    partitions = sorted(partition_to_vars.keys())
    if len(partitions) == 0:
        raise RuntimeError("Global factor has no variables")

    # Placement policy for global factors:
    # 1) all endpoints in one partition -> place in that block;
    # 2) cross-partition -> place in a majority partition (ties randomized).
    if len(partitions) == 1:
        selected_partition = partitions[0]
    else:
        max_count = max(len(partition_to_vars[p]) for p in partitions)
        majority_partitions = [p for p in partitions if len(partition_to_vars[p]) == max_count]
        selected_partition = majority_partitions[rng.randrange(0, len(majority_partitions))]

    candidate_hosts = partition_to_vars[selected_partition]
    if not candidate_hosts:
        raise RuntimeError("No host candidate found for global factor")

    return candidate_hosts[rng.randrange(0, len(candidate_hosts))]


def _apply_only_gl_factors(gl_ir_file: str) -> list[tuple[int, object, list[int]]]:
    rng = random.Random(233)
    with open(gl_ir_file, "r", encoding="utf-8") as gl_stream:
        global_factor_specs = parseGlobalFactorGGIRfile(gl_stream)

    factor_assignments: list[tuple[int, object, list[int]]] = []

    for var in variables:
        var.functions.clear()
        var.is_global = False
        var.global_vid = 0

    for num_args, type_token, factor_vars in global_factor_specs:
        host_var_id = _choose_only_gl_host(variables, factor_vars, rng)
        factor_line = _parse_factor_line_with_host(f"{num_args} {type_token} {' '.join(str(v) for v in factor_vars)}", host_var_id)
        parsed_func = parseFactorFunction(factor_line, host_var_id)
        variables[host_var_id].functions.append(parsed_func)
        factor_assignments.append((host_var_id, parsed_func, list(factor_vars)))

    global_vars: set[int] = set()
    for num_args, _type_token, factor_vars in global_factor_specs:
        partitions = {variables[var_id].partition for var_id in factor_vars}
        if len(partitions) > 1:
            global_vars.update(factor_vars)

    global_vid_counter = 0
    for var_id in sorted(global_vars):
        variables[var_id].is_global = True
        variables[var_id].global_vid = global_vid_counter
        global_vid_counter += 1

    return factor_assignments


def _compute_shared_variable_set(variables) -> set[int]:
    shared_vars: set[int] = set()
    for host_id, host_var in enumerate(variables):
        for func in host_var.functions:
            for dep_id in func.args:
                if variables[dep_id].partition != host_var.partition:
                    shared_vars.add(host_id)
                    break
            if host_id in shared_vars:
                break
    return shared_vars


def main(argv: list[str]) -> int:
    try:
        ir_file, data_file, out_dir, config_file, hex_out_dir, only_gl, gl_ir, partition_count_cli = _parse_cli(argv)
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    if only_gl:
        if gl_ir is None:
            print("--only-gl requires --gl-ir <path>", file=sys.stderr)
            return 1
        if not os.path.isfile(gl_ir):
            print(f"GL IR file not found: {gl_ir}", file=sys.stderr)
            return 1
        base_out_name = os.path.basename(out_dir.rstrip("/\\"))
        if not out_dir.endswith("_only_gl"):
            out_dir = f"{out_dir}_only_gl"
        if hex_out_dir is not None and not hex_out_dir.endswith("_only_gl"):
            hex_out_dir = f"{hex_out_dir}_only_gl"
        print(f"[ONLY_GL] base_ir={ir_file} gl_ir={gl_ir} out_dir={out_dir}")
        config_map["ONLY_GL_MODE"] = 1
    else:
        base_out_name = os.path.basename(out_dir.rstrip("/\\"))
        config_map["ONLY_GL_MODE"] = 0

    with open(ir_file, "r", encoding="utf-8") as irfile_stream, \
        open(config_file, "r", encoding="utf-8") as config_stream:
        read_from_config(config_stream)

        variables.clear()
        datamem_content.clear()

        parseGGIRfile(irfile_stream, variables, datamem_content)

        if _needs_external_data(datamem_content):
            if data_file is None:
                raise RuntimeError(
                    "GGIR contains external Data(Dx) payload but no data file was provided."
                )
            with open(data_file, "rb") as datafile_stream:
                read_datafile(datafile_stream, datamem_content)

        early_publish = False
        assert "COLORING_ALGORITHM" in config_map
        os.makedirs(out_dir, exist_ok=True)
        compile_time_total = 0.0
        precision_report = _write_precision_estimation_report(out_dir)
        print(f"[PRECISION_EST] wrote {precision_report}")
        with open(os.path.join(out_dir, "color_map.log"), "w", encoding="utf-8") as log_stream:
            dep_graph_start = time.perf_counter()
            prepare_dep_graph(variables)
            _print_stage_time("color_map.prepare_dep_graph", time.perf_counter() - dep_graph_start)

            coloring_start = time.perf_counter()
            if config_map["COLORING_ALGORITHM"] == 0:
                coloring_num = greedy_coloring(variables)
            elif config_map["COLORING_ALGORITHM"] == 1:
                coloring_num = welsh_powell_coloring(variables)
            elif config_map["COLORING_ALGORITHM"] == 2:
                coloring_num = DSATUR_coloring(variables)
            elif config_map["COLORING_ALGORITHM"] == 3:
                _coloring_file = f"backend/opt/manual/{base_out_name}_coloring.txt"
                if not os.path.isfile(_coloring_file):
                    raise FileNotFoundError(
                        f"Manual coloring file not found: '{_coloring_file}'\n"
                        f"Expected a file named '{base_out_name}_coloring.txt' "
                        f"under compiler/backend/opt/manual/"
                    )
                coloring_num = manual_coloring(_coloring_file, variables)
            elif config_map["COLORING_ALGORITHM"] == 4:
                # Algorithm 4 runs a partition-aware balanced coloring after partitioning.
                # Use DSATUR as an initial coloring for partitioners that need color sets.
                coloring_num = DSATUR_coloring(variables)
            else:
                raise RuntimeError("Unknown COLORING_ALGORITHM in config.")
            coloring_elapsed = time.perf_counter() - coloring_start
            compile_time_total += coloring_elapsed
            _print_stage_time("color_map.coloring", coloring_elapsed)

            profile_coloring_start = time.perf_counter()
            color_distribution: list[set[int]] = [set() for _ in range(coloring_num)]
            profile_coloring(variables, color_distribution, log_stream)
            _print_stage_time("color_map.profile_coloring", time.perf_counter() - profile_coloring_start)

            if "PARTITION_COUNT" in str_config_map:
                raise RuntimeError(
                    "PARTITION_COUNT must be an integer in config. "
                    f"Got: {str_config_map['PARTITION_COUNT']}"
                )

            partition_count_cfg = config_map.get("PARTITION_COUNT")
            if partition_count_cli is not None and partition_count_cli <= 0:
                raise RuntimeError(
                    f"Invalid --partition-count value: {partition_count_cli}. Expected a positive integer."
                )
            if partition_count_cfg is not None and partition_count_cfg <= 0:
                raise RuntimeError(
                    f"Invalid PARTITION_COUNT value in config: {partition_count_cfg}. Expected a positive integer."
                )

            has_explicit_partition_override = (
                (partition_count_cli is not None)
                or (partition_count_cfg is not None)
                or ("PARTITION_COUNT" in str_config_map)
            )

            explicit_policy = any(key in config_map for key in (
                "COLORING_BROADCAST_PEAK", "COLORING_REPLICA_AWARE", "COLORING_EARLY_PUBLISH",
                "COLORING_EXTRA_COLORS"))
            selective = config_map["COLORING_ALGORITHM"] == 4 and config_map.get(
                "COLORING_SELECTIVE_RETRY", not explicit_policy)
            partitioning_start = time.perf_counter()
            if config_map["PARTITIONING_ALGORITHM"] == 5:
                if has_explicit_partition_override:
                    raise RuntimeError(
                        "PARTITION_COUNT/--partition-count cannot be used when "
                        "PARTITIONING_ALGORITHM=5 (manual mapping)."
                    )
                _partition_file = f"backend/opt/manual/{base_out_name}_partition.txt"
                if not os.path.isfile(_partition_file):
                    raise FileNotFoundError(
                        f"Manual partition file not found: '{_partition_file}'\n"
                        f"Expected a file named '{base_out_name}_partition.txt' "
                        f"under compiler/backend/opt/manual/"
                    )
                partitioning_num = manual_mapping(_partition_file, variables)
            else:
                if partition_count_cli is not None:
                    partitioning_num = partition_count_cli
                elif partition_count_cfg is not None:
                    partitioning_num = partition_count_cfg
                elif config_map.get("ESTIMATE_PARTITION_WAYS_ENABLE", 1) == 0:
                    partitioning_num = 64
                else:
                    partitioning_num = estimate_ways_num(variables)

                if config_map["PARTITIONING_ALGORITHM"] == 0:
                    hash_partitioning(variables, color_distribution, partitioning_num)
                elif config_map["PARTITIONING_ALGORITHM"] == 1:
                    detailed_balanced_partitioning(variables, color_distribution, partitioning_num)
                elif config_map["PARTITIONING_ALGORITHM"] == 2:
                    detailed_balanced_LDG_partitioning(variables, color_distribution, partitioning_num)
                elif config_map["PARTITIONING_ALGORITHM"] == 4:
                    metis_partitioning(variables, partitioning_num,
                                       rebalance=config_map.get("METIS_POST_COLOR_REBALANCE", selective))
                elif config_map["PARTITIONING_ALGORITHM"] == 6:
                    kahypar_partitioning(variables, partitioning_num)
                else:
                    raise RuntimeError("Unknown PARTITIONING_ALGORITHM in config.")
            partitioning_elapsed = time.perf_counter() - partitioning_start
            compile_time_total += partitioning_elapsed
            _print_stage_time("color_map.partitioning", partitioning_elapsed)

            if config_map["COLORING_ALGORITHM"] == 4:
                recolor_start = time.perf_counter()
                broadcast_balance = config_map.get("COLORING_REPLICA_AWARE", 0)
                peak_only = selective or config_map.get("COLORING_BROADCAST_PEAK", 0)
                coloring_num = balanced_satur_coloring_after_partition(
                    variables,
                    base_color_count=coloring_num,
                    allow_extra_colors=0 if broadcast_balance or peak_only else config_map.get("COLORING_EXTRA_COLORS", 2),
                )
                if broadcast_balance or peak_only:
                    early_publish = refine_broadcast_coloring(variables, coloring_num, peak_only=bool(peak_only))
                if selective:
                    from .selective_coloring import refine_selectively
                    coloring_num = refine_selectively(variables, coloring_num, partitioning_num)
                color_distribution = [set() for _ in range(coloring_num)]
                profile_coloring(variables, color_distribution, log_stream)
                recolor_elapsed = time.perf_counter() - recolor_start
                compile_time_total += recolor_elapsed
                _print_stage_time("color_map.recolor_after_partition", recolor_elapsed)

            profile_partitioning_start = time.perf_counter()
            profile_partitioning(variables, color_distribution, partitioning_num, log_stream)
            _print_stage_time("color_map.profile_partitioning", time.perf_counter() - profile_partitioning_start)

        new_lmem_mode = int(config_map.get("NEW_LMEM_ENABLE", 0)) == 1

        factor_assignments: list[tuple[int, object, list[int]]] = []
        if only_gl:
            if gl_ir is None:
                raise RuntimeError("--only-gl requires --gl-ir <path>")
            factor_assignments = _apply_only_gl_factors(gl_ir)
        else:
            global_dependency_set(variables)

        if new_lmem_mode:
            # NEW_LMEM address model uses a unified per-variable index for instruction operands,
            # while keeping is_global semantics as the original shared-variable marking.
            shared_vars = _compute_shared_variable_set(variables)
            for var in variables:
                var.is_global = (var.id in shared_vars)
                var.global_vid = var.id

        if only_gl:
            output_start = time.perf_counter()
            output_only_gl_factor_machine_code(out_dir, variables, factor_assignments)
            output_elapsed = time.perf_counter() - output_start
            compile_time_total += output_elapsed
            _print_stage_time("backend.output_machine_code", output_elapsed)
            _print_compile_time(compile_time_total)
            if hex_out_dir is not None:
                _convert_hex_outputs(out_dir, hex_out_dir)
            return 0

        with open(os.path.join(out_dir, "color_map.log"), "a", encoding="utf-8") as log_stream:
            mapping_start = time.perf_counter()
            early_publish = bool(config_map.get("COLORING_EARLY_PUBLISH", early_publish))
            detailed_mapping(variables, blocks, coloring_num, partitioning_num, log_stream, early_publish)
            mapping_elapsed = time.perf_counter() - mapping_start
            compile_time_total += mapping_elapsed
            _print_stage_time("backend.detailed_mapping", mapping_elapsed)

        instructions_start = time.perf_counter()
        generate_instructions()
        packs_load_bit_data(variables, blocks, datamem_content)
        _print_stage_time("backend.generate_instructions_and_load_data", time.perf_counter() - instructions_start)

        output_start = time.perf_counter()
        output_machine_code(out_dir, blocks)
        output_elapsed = time.perf_counter() - output_start
        compile_time_total += output_elapsed
        _print_stage_time("backend.output_machine_code", output_elapsed)
        _print_compile_time(compile_time_total)

        if hex_out_dir is not None:
            if only_gl:
                print("[ONLY_GL] skip tmp_to_hex conversion (control-less instruction flow).")
            else:
                _convert_hex_outputs(out_dir, hex_out_dir)

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
