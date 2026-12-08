from __future__ import annotations

import re
import struct
from typing import BinaryIO, TextIO

from .bitset_utils import cpp_stoi
from .mci_struct import DataMemVec, FFType, FactorFunction, Variable


def parseVariableHeader(line: str) -> Variable:
    tokens = line.split()
    prefix = tokens[0]

    var = Variable()
    var.num_labels = int(tokens[1])
    token = tokens[2]

    var.id = cpp_stoi(prefix[3:-1])
    var.accumulation_mode = token == "+"
    return var


def _split_factor_spec(type_token: str) -> tuple[str, str | None]:
    match = re.match(r"^([A-Za-z0-9_.]+)(?:\((.*)\))?$", type_token)
    if not match:
        return type_token, None
    return match.group(1), match.group(2)


def _infer_assign_data_id(host_var_id: int, arg_tokens: list[str]) -> int:
    if len(arg_tokens) > 0 and arg_tokens[0] == "$":
        return host_var_id
    for token in arg_tokens:
        if token == "$":
            continue
        return int(token)
    return host_var_id


def _ensure_datamem_slot(datamem_content: list[DataMemVec], data_id: int) -> DataMemVec:
    while len(datamem_content) <= data_id:
        next_id = len(datamem_content)
        datamem_content.append(DataMemVec(data_id=next_id))
    dmv = datamem_content[data_id]
    dmv.data_id = data_id
    return dmv


def _parse_assign_data_line(line: str) -> list[float]:
    match = re.match(r"^-D\((\d+)\)\s*(.*)$", line)
    if not match:
        raise RuntimeError(f"Invalid Assign data line: '{line}'")

    expected_depth = int(match.group(1))
    rest = match.group(2).strip()
    values = [] if rest == "" else [float(token) for token in rest.split()]

    if len(values) != expected_depth:
        raise RuntimeError(
            f"Assign data length mismatch: expected {expected_depth}, got {len(values)} in line '{line}'"
        )
    return values


def parseFactorFunction(line: str, host_var_id: int) -> FactorFunction:
    tokens = line.split()
    func = FactorFunction()

    num_args = int(tokens[0])
    type_token = tokens[1]
    arg_tokens = tokens[2 : 2 + num_args]

    factor_name, factor_param = _split_factor_spec(type_token)

    if factor_name == "Data":
        func.type = FFType.Data
        if factor_param is None:
            raise RuntimeError(f"Data factor missing data id: '{line}'")
        data_id = cpp_stoi(factor_param[1:])
        func.data_id = data_id

        for arg in arg_tokens:
            if arg == "$":
                continue
            func.args.append(int(arg))

    elif factor_name == "Assign":
        func.type = FFType.Data
        func.data_id = _infer_assign_data_id(host_var_id, arg_tokens)

        for arg in arg_tokens:
            if arg == "$":
                continue
            func.args.append(int(arg))

    elif factor_name == "Potts":
        func.type = FFType.Potts
        if factor_param is not None and factor_param != "":
            func.factor_param = float(factor_param)
        else:
            func.factor_param = 1.0
        for arg in arg_tokens:
            if arg == "$":
                continue
            func.args.append(int(arg))

    elif factor_name == "Lin":
        func.type = FFType.Lin
        if factor_param is not None and factor_param != "":
            func.factor_param = float(factor_param)
        for arg in arg_tokens:
            if arg == "$":
                continue
            func.args.append(int(arg))

    elif factor_name == "Quad":
        func.type = FFType.Quad
        if factor_param is not None and factor_param != "":
            func.factor_param = float(factor_param)
        for arg in arg_tokens:
            if arg == "$":
                continue
            func.args.append(int(arg))

    elif factor_name == "QUBO.Q":
        func.type = FFType.QuboQ
        if factor_param is not None and factor_param != "":
            func.factor_param = float(factor_param)
        else:
            func.factor_param = 1.0
        for arg in arg_tokens:
            if arg == "$":
                continue
            func.args.append(int(arg))
    elif factor_name == "CNF":
        func.type = FFType.CNF
        if factor_param is None:
            raise RuntimeError(f"CNF factor missing bit pattern: '{line}'")
        if len(factor_param) != num_args:
            raise RuntimeError(
                f"CNF arity/bit-pattern mismatch: arity={num_args}, bits='{factor_param}' in line '{line}'"
            )
        if any(ch not in ("0", "1") for ch in factor_param):
            raise RuntimeError(f"CNF bit pattern must be binary, got '{factor_param}' in line '{line}'")

        func.cnf_unsat_bits = factor_param
        ordered_vars: list[int] = []
        is_host_lit: list[bool] = []
        for arg in arg_tokens:
            if arg == "$":
                ordered_vars.append(host_var_id)
                is_host_lit.append(True)
            else:
                v = int(arg)
                ordered_vars.append(v)
                func.args.append(v)
                is_host_lit.append(False)
        if len(ordered_vars) != num_args:
            raise RuntimeError(f"CNF ordered var parse failed in line '{line}'")
        func.cnf_ordered_vars = ordered_vars
        func.cnf_is_host_lit = is_host_lit
    else:
        raise RuntimeError(f"Unsupported factor type in GGIR: '{type_token}'")

    return func


def parseGGIRfile(
    irfile_stream: TextIO,
    variables: list[Variable],
    datamem_content: list[DataMemVec],
) -> None:
    current_var = Variable()
    parsing_variable = False
    pending_assign_factor: FactorFunction | None = None

    if irfile_stream.closed:
        raise RuntimeError("Error: Cannot open GGIR file")

    for raw_line in irfile_stream:
        line = raw_line.rstrip("\n").strip()
        if line == "":
            continue

        if pending_assign_factor is not None:
            assign_values = _parse_assign_data_line(line)
            dmv = _ensure_datamem_slot(datamem_content, pending_assign_factor.data_id)
            if len(dmv.data) == 0:
                dmv.data = assign_values
                dmv.inline_data = True
            else:
                if len(dmv.data) != len(assign_values):
                    raise RuntimeError(
                        f"Assign data size mismatch for D{pending_assign_factor.data_id}: "
                        f"existing={len(dmv.data)}, incoming={len(assign_values)}"
                    )
                for old_val, new_val in zip(dmv.data, assign_values):
                    if abs(old_val - new_val) > 1e-12:
                        raise RuntimeError(
                            f"Assign data mismatch for D{pending_assign_factor.data_id}: "
                            f"existing and incoming payload differ"
                        )
            pending_assign_factor = None
            continue

        if line.find("VP") == 0:
            if parsing_variable:
                variables.append(current_var)
            current_var = parseVariableHeader(line)
            current_var.functions.clear()
            parsing_variable = True
            continue

        if parsing_variable and line[0].isdigit():
            parsed_func = parseFactorFunction(line, current_var.id)
            current_var.functions.append(parsed_func)

            factor_name, _ = _split_factor_spec(line.split()[1])
            if factor_name == "Assign":
                pending_assign_factor = parsed_func
            continue

        tokens = line.split()
        if tokens[0] == "D*":
            if len(tokens) < 4:
                continue
            entry_num = int(tokens[1])
            vector_width = int(tokens[2])
            total_data_num = int(tokens[3])

            for i in range(total_data_num):
                dmv = _ensure_datamem_slot(datamem_content, i)
                if len(dmv.data) == 0:
                    dmv.data = [0.0] * (entry_num * vector_width)
                    dmv.inline_data = False
        else:
            if tokens[0].startswith("D"):
                did = tokens[0]
                if len(tokens) < 2:
                    continue
                data_number = int(tokens[1])
                data_id = int(did[1:])

                dmv = _ensure_datamem_slot(datamem_content, data_id)
                if len(dmv.data) == 0:
                    dmv.data = [0.0] * data_number
                    dmv.inline_data = False

    if parsing_variable:
        variables.append(current_var)

    if pending_assign_factor is not None:
        raise RuntimeError("Assign factor missing trailing -D(...) data line")


def parseGlobalFactorGGIRfile(irfile_stream: TextIO) -> list[tuple[int, str, list[int]]]:
    factors: list[tuple[int, str, list[int]]] = []

    if irfile_stream.closed:
        raise RuntimeError("Error: Cannot open GGIR file")

    for raw_line in irfile_stream:
        line = raw_line.rstrip("\n").strip()
        if line == "":
            continue
        if line.startswith("#") or line.startswith("//"):
            continue

        tokens = line.split()
        if len(tokens) < 2:
            continue
        if not tokens[0][0].isdigit():
            continue

        num_args = int(tokens[0])
        type_token = tokens[1]
        arg_tokens = tokens[2 : 2 + num_args]

        if len(arg_tokens) != num_args:
            raise RuntimeError(f"Global GGIR factor arity mismatch in line: '{line}'")
        if any(token == "$" for token in arg_tokens):
            raise RuntimeError(f"Global GGIR file must not contain '$': '{line}'")

        factors.append((num_args, type_token, [int(token) for token in arg_tokens]))

    return factors


def read_datafile(datafile_stream: BinaryIO, datamem_content: list[DataMemVec]) -> None:
    for i in range(len(datamem_content)):
        if datamem_content[i].inline_data:
            continue
        for j in range(len(datamem_content[i].data)):
            raw = datafile_stream.read(8)
            if len(raw) != 8:
                raise RuntimeError("Error: data file is shorter than expected")
            datamem_content[i].data[j] = struct.unpack("d", raw)[0]
