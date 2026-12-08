from __future__ import annotations

import random
import os
import sys
import json
import re
from dataclasses import dataclass


MEM_DATA_WIDTH = 16
INSTR_DATA_WIDTH = 20
DTT_DATA_WIDTH = 13
LABEL_DATA_WIDTH = 8


@dataclass(frozen=True)
class Metadata:
    variable_num: int
    block_num: int
    phase_num: int
    compile_time_sec: float | None = None


@dataclass(frozen=True)
class LabelInitVar:
    var_id: int
    num_labels: int
    block_id: int
    local_vid: int
    is_global: bool
    global_vid: int
    phase_field: int = 0
    dtt_target: int = 0
    is_global_field: int = 0
    state_field: int = 0


@dataclass(frozen=True)
class LabelInitSpec:
    init_mode: int
    init_seed: int | str
    uniform_label: int
    llmem_sub_mem_num: int
    glmem_sub_mem_num: int
    init_state_file: str | None
    vars: list[LabelInitVar]
    new_lmem_enable: bool


class ParseError(RuntimeError):
    pass


class _LineReader:
    def __init__(self, filepath: str):
        self.filepath = filepath
        self.stream = open(filepath, "r", encoding="utf-8")
        self.line_no = 0

    def close(self) -> None:
        self.stream.close()

    def read_line(self) -> str:
        line = self.stream.readline()
        if line == "":
            raise ParseError(f"Unexpected EOF in {self.filepath} at line {self.line_no}")
        self.line_no += 1
        return line.rstrip("\n")

    def expect(self, expected: str) -> None:
        got = self.read_line()
        if got != expected:
            raise ParseError(
                f"Unexpected line in {self.filepath}:{self.line_no}, "
                f"expected '{expected}', got '{got}'"
            )


def _parse_binary_prefix(line: str, width: int, filepath: str, line_no: int) -> int:
    if len(line) < width:
        raise ParseError(f"Line too short in {filepath}:{line_no}, expected >= {width} bits")
    bit_part = line[:width]
    if any(ch not in "01" for ch in bit_part):
        raise ParseError(f"Invalid bit string in {filepath}:{line_no}: '{bit_part}'")
    return int(bit_part, 2)


def read_metadata(metadata_file: str) -> Metadata:
    variable_num: int | None = None
    block_num: int | None = None
    phase_num: int | None = None
    compile_time_sec: float | None = None

    with open(metadata_file, "r", encoding="utf-8") as stream:
        for raw_line in stream:
            line = raw_line.strip()
            if not line:
                continue
            if line.startswith("Total Variables:"):
                try:
                    variable_num = int(line.split(":", 1)[1].strip())
                except ValueError as exc:
                    raise ParseError(f"Invalid metadata numeric fields in {metadata_file}") from exc
            elif line.startswith("Total Blocks:"):
                try:
                    block_num = int(line.split(":", 1)[1].strip())
                except ValueError as exc:
                    raise ParseError(f"Invalid metadata numeric fields in {metadata_file}") from exc
            elif line.startswith("Total Phases:"):
                try:
                    phase_num = int(line.split(":", 1)[1].strip())
                except ValueError as exc:
                    raise ParseError(f"Invalid metadata numeric fields in {metadata_file}") from exc
            elif line.startswith("Compile Time Seconds:"):
                try:
                    compile_time_sec = float(line.split(":", 1)[1].strip())
                except ValueError as exc:
                    raise ParseError(f"Invalid metadata numeric fields in {metadata_file}") from exc

    if variable_num is None or block_num is None or phase_num is None:
        raise ParseError(f"Invalid metadata format in {metadata_file}")

    return Metadata(
        variable_num=variable_num,
        block_num=block_num,
        phase_num=phase_num,
        compile_time_sec=compile_time_sec,
    )


def _load_datamem(datamem_file: str, block_num: int) -> list[list[int]]:
    entries: list[list[int]] = [[] for _ in range(block_num * 8)]
    reader = _LineReader(datamem_file)
    try:
        for block in range(block_num):
            reader.expect(f"// Block {block}")
            for unit in range(4):
                for half in range(2):
                    reader.expect(f"// Unit {unit}({half})")
                    mem_index = block * 8 + unit * 2 + half
                    end_marker = f"// end of Unit {unit}({half})"
                    while True:
                        line = reader.read_line()
                        if line == end_marker:
                            break
                        entries[mem_index].append(
                            _parse_binary_prefix(
                                line,
                                MEM_DATA_WIDTH,
                                datamem_file,
                                reader.line_no,
                            )
                        )
    finally:
        reader.close()
    return entries


def _load_instrmem(instrmem_file: str, block_num: int, phase_num: int) -> tuple[list[list[int]], list[int]]:
    entries: list[list[int]] = [[] for _ in range(block_num * 4)]
    entry_size: list[int] = [0 for _ in range(block_num * 4)]

    reader = _LineReader(instrmem_file)
    try:
        for block in range(block_num):
            reader.expect(f"// Block {block}")
            for unit in range(4):
                mem_index = block * 4 + unit
                reader.expect(f"// Unit {unit}")

                first_line = reader.read_line()
                if first_line.startswith("// Phase "):
                    phase_start = 0
                    current_phase_line = first_line
                    for phase in range(phase_num):
                        if len(entries[mem_index]) != phase_start:
                            raise ParseError(
                                f"Phase start PC mismatch in {instrmem_file}:{reader.line_no}, "
                                f"expected {phase_start}, actual {len(entries[mem_index])}"
                            )

                        phase_prefix = f"// Phase {phase}"
                        if not current_phase_line.startswith(phase_prefix):
                            raise ParseError(
                                f"Unexpected line in {instrmem_file}:{reader.line_no}, "
                                f"expected prefix '{phase_prefix}', got '{current_phase_line}'"
                            )

                        l_idx = current_phase_line.find("[")
                        r_idx = current_phase_line.find("]")
                        if l_idx < 0 or r_idx < 0 or r_idx <= l_idx + 1:
                            raise ParseError(
                                f"Invalid phase header in {instrmem_file}:{reader.line_no}: '{current_phase_line}'"
                            )
                        phase_end = int(current_phase_line[l_idx + 1 : r_idx])
                        if phase == phase_num - 1:
                            entry_size[mem_index] = phase_end + 1

                        phase_entry_count = 0
                        while True:
                            line = reader.read_line()
                            if line == f"// end of Phase {phase}":
                                break
                            if line.startswith("// Pack"):
                                continue
                            entries[mem_index].append(
                                _parse_binary_prefix(
                                    line,
                                    INSTR_DATA_WIDTH,
                                    instrmem_file,
                                    reader.line_no,
                                )
                            )
                            phase_entry_count += 1

                        if len(entries[mem_index]) != phase_start + phase_entry_count:
                            raise ParseError(
                                f"Instruction phase layout mismatch in {instrmem_file}:{reader.line_no}"
                            )
                        if len(entries[mem_index]) != phase_end + 1:
                            raise ParseError(
                                f"Phase end PC mismatch in {instrmem_file}:{reader.line_no}, "
                                f"phase {phase}, expected {phase_end + 1} entries, "
                                f"actual {len(entries[mem_index])}"
                            )

                        phase_start = phase_end + 1
                        if phase != phase_num - 1:
                            current_phase_line = reader.read_line()

                    reader.expect(f"// end of Unit {unit}")
                else:
                    # only_gl factor-centric format: no phase headers, straight factor stream.
                    line = first_line
                    while True:
                        if line == f"// end of Unit {unit}":
                            break
                        if not line.startswith("//"):
                            entries[mem_index].append(
                                _parse_binary_prefix(
                                    line,
                                    INSTR_DATA_WIDTH,
                                    instrmem_file,
                                    reader.line_no,
                                )
                            )
                        line = reader.read_line()
                    entry_size[mem_index] = len(entries[mem_index])
    finally:
        reader.close()
    return entries, entry_size


def _load_dttmem(dttmem_file: str, block_num: int) -> list[list[int]]:
    entries: list[list[int]] = [[] for _ in range(block_num)]
    reader = _LineReader(dttmem_file)
    try:
        for block in range(block_num):
            reader.expect(f"// Block {block}")
            variable_count_line = reader.read_line().strip()
            try:
                variable_count = int(variable_count_line)
            except ValueError as exc:
                raise ParseError(
                    f"Invalid block variable count in {dttmem_file}:{reader.line_no}: '{variable_count_line}'"
                ) from exc

            for _ in range(variable_count):
                line = reader.read_line().strip()
                if len(line) != DTT_DATA_WIDTH or any(ch not in "01" for ch in line):
                    raise ParseError(
                        f"Invalid DTT entry in {dttmem_file}:{reader.line_no}: '{line}'"
                    )
                entries[block].append(int(line, 2))
    finally:
        reader.close()
    return entries


def _write_hex_lines(file_path: str, values: list[int], width_bits: int) -> None:
    width_hex = (width_bits + 3) // 4
    with open(file_path, "w", encoding="utf-8") as out:
        for value in values:
            out.write(f"{value:0{width_hex}X}\n")


def _load_label_init(label_init_file: str, expected_variable_num: int) -> LabelInitSpec | None:
    if not os.path.exists(label_init_file):
        return None

    parsed_int: dict[str, int] = {}
    parsed_str: dict[str, str] = {}
    vars_list: list[LabelInitVar] = []

    with open(label_init_file, "r", encoding="utf-8") as stream:
        for line_no, raw_line in enumerate(stream, start=1):
            line = raw_line.strip()
            if line == "" or line.startswith("#"):
                continue
            tokens = line.split()
            if tokens[0] == "VAR":
                if len(tokens) not in (7, 11):
                    raise ParseError(
                        f"Invalid VAR line in {label_init_file}:{line_no}: '{line}'"
                    )
                phase_field = int(tokens[7]) if len(tokens) == 11 else 0
                dtt_target = int(tokens[8]) if len(tokens) == 11 else 0
                is_global_field = int(tokens[9]) if len(tokens) == 11 else int(tokens[5])
                state_field = int(tokens[10]) if len(tokens) == 11 else 0
                vars_list.append(
                    LabelInitVar(
                        var_id=int(tokens[1]),
                        num_labels=int(tokens[2]),
                        block_id=int(tokens[3]),
                        local_vid=int(tokens[4]),
                        is_global=(int(tokens[5]) != 0),
                        global_vid=int(tokens[6]),
                        phase_field=phase_field,
                        dtt_target=dtt_target,
                        is_global_field=is_global_field,
                        state_field=state_field,
                    )
                )
            elif len(tokens) == 2:
                try:
                    parsed_int[tokens[0]] = int(tokens[1])
                except ValueError:
                    parsed_str[tokens[0]] = tokens[1]
            else:
                raise ParseError(
                    f"Invalid line in {label_init_file}:{line_no}: '{line}'"
                )

    required_keys = [
        "LABEL_INIT_MODE",
        "LABEL_INIT_SEED",
        "LABEL_INIT_UNIFORM_LABEL",
        "LLMEM_SUB_MEM_NUM",
        "GLMEM_SUB_MEM_NUM",
        "VARIABLE_NUM",
    ]
    for key in required_keys:
        if key not in parsed_int and key not in parsed_str:
            raise ParseError(f"Missing key '{key}' in {label_init_file}")

    if parsed_int["VARIABLE_NUM"] != expected_variable_num:
        raise ParseError(
            f"Variable count mismatch in {label_init_file}: "
            f"metadata={expected_variable_num}, label_init={parsed_int['VARIABLE_NUM']}"
        )
    if len(vars_list) != expected_variable_num:
        raise ParseError(
            f"VAR line count mismatch in {label_init_file}: "
            f"expected {expected_variable_num}, got {len(vars_list)}"
        )

    vars_list.sort(key=lambda item: item.var_id)
    for i, v in enumerate(vars_list):
        if v.var_id != i:
            raise ParseError(
                f"VAR id order mismatch in {label_init_file}: expected {i}, got {v.var_id}"
            )

    init_state_file = parsed_str.get("LABEL_INIT_STATE_FILE")
    if init_state_file is not None and not os.path.isabs(init_state_file):
        init_state_file = os.path.normpath(os.path.join(os.path.dirname(label_init_file), init_state_file))

    init_seed = parsed_str.get("LABEL_INIT_SEED")
    if init_seed is None:
        init_seed = parsed_int["LABEL_INIT_SEED"]

    return LabelInitSpec(
        init_mode=parsed_int["LABEL_INIT_MODE"],
        init_seed=init_seed,
        uniform_label=parsed_int["LABEL_INIT_UNIFORM_LABEL"],
        llmem_sub_mem_num=parsed_int["LLMEM_SUB_MEM_NUM"],
        glmem_sub_mem_num=parsed_int["GLMEM_SUB_MEM_NUM"],
        init_state_file=init_state_file,
        vars=vars_list,
        new_lmem_enable=(parsed_int.get("NEW_LMEM_ENABLE", 0) == 1),
    )


def _load_explicit_state_values(state_file: str, expected_len: int) -> list[int]:
    if not os.path.isfile(state_file):
        raise ParseError(f"Explicit init-state file not found: {state_file}")

    with open(state_file, "r", encoding="utf-8") as stream:
        content = stream.read().strip()

    if content == "":
        raise ParseError(f"Explicit init-state file is empty: {state_file}")

    try:
        parsed = json.loads(content)
        if isinstance(parsed, list):
            state_values = [int(value) for value in parsed]
        else:
            raise ValueError
    except Exception:
        tokens = [token for token in re.split(r"[\s,]+", content) if token]
        state_values = [int(token) for token in tokens]

    if len(state_values) != expected_len:
        raise ParseError(
            f"Explicit init-state length mismatch in {state_file}: "
            f"expected {expected_len}, got {len(state_values)}"
        )
    return state_values


def _decode_submem_address(addr: int, sub_mem_num: int) -> tuple[int, int]:
    if sub_mem_num <= 0:
        raise ParseError(f"Invalid SUB_MEM_NUM: {sub_mem_num}")
    if addr < 0:
        raise ParseError(f"Address must be non-negative: {addr}")

    if (sub_mem_num & (sub_mem_num - 1)) == 0:
        sel_bits = sub_mem_num.bit_length() - 1
        submem = addr & (sub_mem_num - 1)
        subaddr = addr >> sel_bits
    else:
        submem = addr % sub_mem_num
        subaddr = addr // sub_mem_num
    return submem, subaddr


def _set_submem_value(mem: list[list[int]], submem: int, subaddr: int, value: int) -> None:
    if submem < 0 or submem >= len(mem):
        raise ParseError(f"Sub memory index out of range: {submem}")
    if subaddr < 0:
        raise ParseError(f"Sub memory address must be non-negative: {subaddr}")
    while len(mem[submem]) <= subaddr:
        mem[submem].append(0)
    mem[submem][subaddr] = value


def _collect_new_lmem_used_local_addrs(instr_entries: list[list[int]], block_num: int) -> list[set[int]]:
    # Track local-label address usage from instruction streams so llmem init aligns with real accesses.
    per_block_used: list[set[int]] = [set() for _ in range(block_num)]

    # Keep opcode/func definitions local to this converter to avoid backend module coupling.
    OP_REG = 0b00
    OP_IM = 0b01
    OP_CTRL = 0b11

    FUNC_SMOOTH_L = 0b00000
    FUNC_SMOOTH_Q = 0b00001
    FUNC_SMOOTH_P = 0b00010
    FUNC_SMOOTH_QUBO = 0b00011
    FUNC_SMOOTH_P_BIN = 0b00110
    FUNC_SMOOTH_QUBO_BIN = 0b00111
    FUNC_FTMP_AND_L = 0b01011
    FUNC_FTMP_AND_NL = 0b01100
    FUNC_CTRL_BATCH_FINISH = 0b01000
    FUNC_CTRL_ALL_FINISH = 0b01001
    FUNC_CTRL_ALL_FINISH_L = 0b01101
    FUNC_CTRL_LOAD_LABEL = 0b11001

    label_imm_funcs = {
        FUNC_SMOOTH_L,
        FUNC_SMOOTH_Q,
        FUNC_SMOOTH_P,
        FUNC_SMOOTH_QUBO,
        FUNC_SMOOTH_P_BIN,
        FUNC_SMOOTH_QUBO_BIN,
        FUNC_FTMP_AND_L,
        FUNC_FTMP_AND_NL,
    }
    label_ctrl_funcs = {
        FUNC_CTRL_LOAD_LABEL,
        FUNC_CTRL_BATCH_FINISH,
        FUNC_CTRL_ALL_FINISH,
        FUNC_CTRL_ALL_FINISH_L,
    }

    for block in range(block_num):
        used = per_block_used[block]
        for unit in range(4):
            mem_index = block * 4 + unit
            for instr in instr_entries[mem_index]:
                opcode = instr & 0b11
                func = (instr >> 15) & 0x1F
                addr = (instr >> 2) & ((1 << 13) - 1)

                if opcode == OP_REG:
                    used.add(addr)
                elif opcode == OP_IM and func in label_imm_funcs:
                    used.add(addr)
                elif opcode == OP_CTRL and func in label_ctrl_funcs:
                    used.add(addr)

    return per_block_used


def _build_initial_labels(spec: LabelInitSpec) -> list[int]:
    if isinstance(spec.init_seed, str) and spec.init_seed.strip().lower() == "x":
        if spec.init_state_file is None:
            raise ParseError(
                "LABEL_INIT_SEED is marked as x, but LABEL_INIT_STATE_FILE is missing in label_init.tmp"
            )
        return _load_explicit_state_values(spec.init_state_file, len(spec.vars))

    labels: list[int] = []
    if spec.init_mode == 0:
        rng = random.Random(int(spec.init_seed))
        for var in spec.vars:
            if var.num_labels <= 0:
                raise ParseError(f"Invalid num_labels={var.num_labels} for variable {var.var_id}")
            labels.append(rng.randrange(var.num_labels))
    elif spec.init_mode == 1:
        for var in spec.vars:
            if var.num_labels <= 0:
                raise ParseError(f"Invalid num_labels={var.num_labels} for variable {var.var_id}")
            labels.append(spec.uniform_label)
    else:
        raise ParseError(f"Unknown LABEL_INIT_MODE: {spec.init_mode}")
    return labels


def _write_label_mem_hex(
    dump_hex_prefix: str,
    metadata: Metadata,
    spec: LabelInitSpec,
    instr_entries: list[list[int]],
) -> None:
    init_labels = _build_initial_labels(spec)

    llmem_values: list[list[list[int]]] = [
        [[] for _ in range(spec.llmem_sub_mem_num)]
        for _ in range(metadata.block_num)
    ]
    glmem_values: list[list[int]] = [[] for _ in range(spec.glmem_sub_mem_num)]

    if spec.new_lmem_enable:
        by_global_vid: dict[int, LabelInitVar] = {}
        for var in spec.vars:
            by_global_vid[var.global_vid] = var

        used_local_addrs = _collect_new_lmem_used_local_addrs(instr_entries, metadata.block_num)
        for block in range(metadata.block_num):
            for local_addr in sorted(used_local_addrs[block]):
                var = by_global_vid.get(local_addr)
                if var is None:
                    continue

                label_value = init_labels[var.var_id] & ((1 << LABEL_DATA_WIDTH) - 1)
                ll_submem, ll_subaddr = _decode_submem_address(local_addr, spec.llmem_sub_mem_num)
                is_global_field = 1 if (var.is_global and block != var.block_id) else 0
                ll_entry = (
                    ((label_value & 0xFF) << 30)
                    | ((is_global_field & 0x1) << 29)
                    | ((var.phase_field & 0xFFFF) << 13)
                    | ((var.dtt_target & 0xFFF) << 1)
                    | (var.state_field & 0x1)
                )
                _set_submem_value(llmem_values[block], ll_submem, ll_subaddr, ll_entry)

        for var in spec.vars:
            if var.is_global:
                label_value = init_labels[var.var_id] & ((1 << LABEL_DATA_WIDTH) - 1)
                gl_submem, gl_subaddr = _decode_submem_address(var.global_vid, spec.glmem_sub_mem_num)
                _set_submem_value(glmem_values, gl_submem, gl_subaddr, label_value)
    else:
        for var in spec.vars:
            label_value = init_labels[var.var_id] & ((1 << LABEL_DATA_WIDTH) - 1)

            if var.block_id < 0 or var.block_id >= metadata.block_num:
                raise ParseError(
                    f"Block id out of range for variable {var.var_id}: {var.block_id}, "
                    f"block_num={metadata.block_num}"
                )

            ll_submem, ll_subaddr = _decode_submem_address(var.local_vid, spec.llmem_sub_mem_num)
            _set_submem_value(llmem_values[var.block_id], ll_submem, ll_subaddr, label_value)

            if var.is_global:
                gl_submem, gl_subaddr = _decode_submem_address(var.global_vid, spec.glmem_sub_mem_num)
                _set_submem_value(glmem_values, gl_submem, gl_subaddr, label_value)

    for block in range(metadata.block_num):
        for submem in range(spec.llmem_sub_mem_num):
            out_file = os.path.join(
                dump_hex_prefix,
                f"llmem_block{block}_submem{submem}.hex",
            )
            _write_hex_lines(out_file, llmem_values[block][submem], 38 if spec.new_lmem_enable else LABEL_DATA_WIDTH)

    for submem in range(spec.glmem_sub_mem_num):
        out_file = os.path.join(
            dump_hex_prefix,
            f"glmem_submem{submem}.hex",
        )
        _write_hex_lines(out_file, glmem_values[submem], LABEL_DATA_WIDTH)


def convert_tmp_to_hex(backend_file_prefix: str, dump_hex_prefix: str) -> Metadata:
    data_mem_file = os.path.join(backend_file_prefix, "data_mem.tmp")
    instr_mem_file = os.path.join(backend_file_prefix, "instruction_mem.tmp")
    dtt_mem_file = os.path.join(backend_file_prefix, "dtt_mem.tmp")
    metadata_file = os.path.join(backend_file_prefix, "metadata.tmp")
    label_init_file = os.path.join(backend_file_prefix, "label_init.tmp")

    metadata = read_metadata(metadata_file)
    os.makedirs(dump_hex_prefix, exist_ok=True)

    datamem_entries = _load_datamem(data_mem_file, metadata.block_num)
    instr_entries, instr_entry_size = _load_instrmem(instr_mem_file, metadata.block_num, metadata.phase_num)
    dtt_entries = _load_dttmem(dtt_mem_file, metadata.block_num)

    for block in range(metadata.block_num):
        for unit in range(4):
            for half in range(2):
                mem_index = block * 8 + unit * 2 + half
                out_file = os.path.join(
                    dump_hex_prefix,
                    f"datamem_block{block}_unit{unit}_{half}.hex",
                )
                _write_hex_lines(out_file, datamem_entries[mem_index], MEM_DATA_WIDTH)

    for block in range(metadata.block_num):
        for unit in range(4):
            mem_index = block * 4 + unit
            out_file = os.path.join(
                dump_hex_prefix,
                f"instrmem_block{block}_unit{unit}.hex",
            )
            _write_hex_lines(
                out_file,
                instr_entries[mem_index][: instr_entry_size[mem_index]],
                INSTR_DATA_WIDTH,
            )

    for block in range(metadata.block_num):
        for submem in range(4):
            out_file = os.path.join(
                dump_hex_prefix,
                f"dttmem_block{block}_submem{submem}.hex",
            )
            sub_values = dtt_entries[block][submem::4]
            _write_hex_lines(out_file, sub_values, DTT_DATA_WIDTH)

    label_spec = _load_label_init(label_init_file, metadata.variable_num)
    if label_spec is not None:
        _write_label_mem_hex(dump_hex_prefix, metadata, label_spec, instr_entries)

    return metadata


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(f"Usage: {argv[0]} <tmp_dir> <hex_dir>", file=sys.stderr)
        return 1

    tmp_dir = argv[1]
    hex_dir = argv[2]

    try:
        metadata = convert_tmp_to_hex(tmp_dir, hex_dir)
    except (OSError, ParseError, ValueError) as exc:
        print(f"tmp->hex convert failed: {exc}", file=sys.stderr)
        return 2

    print(
        "Meta data read successfully. "
        f"variable_num: {metadata.variable_num}, "
        f"block_num: {metadata.block_num}, "
        f"phase_num: {metadata.phase_num}"
    )
    if metadata.compile_time_sec is not None:
        print(f"Compile time (metadata): {metadata.compile_time_sec:.6f} s")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
