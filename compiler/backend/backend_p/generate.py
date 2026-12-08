from __future__ import annotations

import math
import os
import random
from typing import TextIO

from .bitset_utils import FixedBitSet
from .mci_struct import (
    ADDR_WIDTH_SZ,
    DATA_WIDTH_SZ,
    DTT_WIDTH_SZ,
    FUNC_CTRL_ALL_FINISH,
    FUNC_CTRL_ALL_FINISH_L,
    FUNC_CTRL_BATCH_FINISH,
    FUNC_CTRL_FTMP_RELAY,
    FUNC_CTRL_GE_FINISH,
    FUNC_CTRL_LOAD_LABEL,
    FUNC_CTRL_PHASE_END,
    FUNC_DATA_READ_COND,
    FUNC_DATA_READ,
    FUNC_FTMP_AND_CL,
    FUNC_FTMP_AND_L,
    FUNC_FTMP_AND_NCL,
    FUNC_FTMP_AND_NL,
    FUNC_SMOOTH_L,
    FUNC_SMOOTH_P,
    FUNC_SMOOTH_P_BIN,
    FUNC_SMOOTH_Q,
    FUNC_SMOOTH_QUBO,
    FUNC_SMOOTH_QUBO_BIN,
    FUNC_WIDTH_SZ,
    FFType,
    INSTR_WIDTH_SZ,
    OP_CTRL,
    OP_IM,
    OP_REG,
    OPCODE_WIDTH_SZ,
    PC_WIDTH_SZ,
    VID_WIDTH_SZ,
    blocks,
    config_map,
    datamem_content,
    str_config_map,
    variables,
)


def is_unit_weight(weight: float) -> bool:
    return abs(weight - 1.0) < 1e-12


def is_weighted_pair_factor(func) -> bool:
    return func.type in (FFType.Potts, FFType.QuboQ) and (not is_unit_weight(func.factor_param))


def _get_config_value(key: str, default=None):
    if key in config_map:
        return config_map[key]
    if key in str_config_map:
        return str_config_map[key]
    return default


def _new_lmem_compiler_enabled() -> bool:
    return int(config_map.get("NEW_LMEM_ENABLE", 0)) == 1


def getInstrNum(functions) -> int:
    instr_num = 0
    only_gl_mode = int(config_map.get("ONLY_GL_MODE", 0)) == 1
    for func in functions:
        if func.type == FFType.Data:
            instr_num += 1 + len(func.args)
        elif func.type in (FFType.Lin, FFType.Quad):
            instr_num += 1
        elif func.type in (FFType.Potts, FFType.QuboQ):
            base = 2 if is_weighted_pair_factor(func) else 1
            # In only_gl mode, pairwise factors evaluate L(a,b) fully from memory
            # by loading one endpoint first, then issuing IMM smooth op for the other.
            if only_gl_mode:
                base += 1
            instr_num += base
        elif func.type == FFType.CNF:
            instr_num += len(func.cnf_ordered_vars) + 1
    instr_num += 1
    return instr_num


def get_variable_update_stats() -> tuple[float, float]:
    if len(variables) == 0:
        return 0.0, 0.0

    total_factors = 0
    total_instr = 0
    for var in variables:
        total_factors += len(var.functions)
        total_instr += getInstrNum(var.functions)

    avg_factors = total_factors / len(variables)
    avg_instr = total_instr / len(variables)
    return avg_factors, avg_instr


def get_hw_avg_instr_per_variable_update(blocks) -> float:
    total_pack_instr = 0
    total_pack_count = 0

    for block in blocks:
        for unit in block.detailed_partition:
            for phase in unit:
                for pack in phase:
                    total_pack_instr += len(pack.instructions)
                    total_pack_count += 1

    if total_pack_count == 0:
        return 0.0
    return total_pack_instr / total_pack_count


def getBatchNum(variable_num_labels: int) -> int:
    return (variable_num_labels + 1) // 2


def getFinalFinishFunc(variable_num_labels: int) -> FixedBitSet:
    if variable_num_labels % 2 == 1:
        return FUNC_CTRL_ALL_FINISH_L
    return FUNC_CTRL_ALL_FINISH


def getDataEntryUsage(function, variable_num_labels: int) -> int:
    assert function.type == FFType.Data
    assert function.data_id == datamem_content[function.data_id].data_id
    return (len(datamem_content[function.data_id].data) // variable_num_labels * getBatchNum(variable_num_labels))


def getWeightedFactorDataUsage(function, variable_num_labels: int) -> int:
    _ = variable_num_labels
    if not is_weighted_pair_factor(function):
        return 0
    return 1


def _encode_scalar_data_entry(value: float, accumulation_mode: bool) -> FixedBitSet:
    if accumulation_mode:
        raw_val = int(round(value * (1 << 8)))
        return FixedBitSet.from_signed(DATA_WIDTH_SZ, raw_val)
    if value == 0:
        return FixedBitSet.from_signed(DATA_WIDTH_SZ, -32768)
    raw_val = int(round(math.log(value) * (1 << 8)))
    return FixedBitSet.from_signed(DATA_WIDTH_SZ, raw_val)


def generateMachineCode(func, host_var_id: int, base_data_addr: int, data_addr_shift_flag: list[bool], only_gl_mode: bool = False) -> None:
    current_datamem_ptr = base_data_addr
    new_lmem_mode = _new_lmem_compiler_enabled()

    instr = FixedBitSet(INSTR_WIDTH_SZ)
    var = variables[host_var_id]

    if func.type == FFType.Data:
        data_id = func.data_id
        data_size = len(datamem_content[data_id].data)
        data_info_Ne = data_size // var.num_labels

        allocated_address = current_datamem_ptr
        current_datamem_ptr += data_info_Ne

        if len(func.args) >= 1:
            for dep_var in func.args:
                instr.reset()
                instr |= OP_REG.to_ulong()

                op1 = variables[dep_var].num_labels
                assert op1 <= 16
                instr |= (FixedBitSet(4, op1).to_ulong() << (OPCODE_WIDTH_SZ + ADDR_WIDTH_SZ))

                if new_lmem_mode:
                    operand_address = variables[dep_var].global_vid
                elif variables[dep_var].partition != variables[host_var_id].partition:
                    assert variables[dep_var].is_global
                    operand_address = variables[dep_var].global_vid
                    if not new_lmem_mode:
                        instr |= (1 << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ - 1))
                else:
                    operand_address = variables[dep_var].local_vid

                instr |= (FixedBitSet(ADDR_WIDTH_SZ, operand_address).to_ulong() << OPCODE_WIDTH_SZ)

                var.instructions.append(instr.copy())

                pd_instr = (
                    f"or = or * {op1} + L["
                    f"{'G' if (variables[dep_var].partition != variables[host_var_id].partition and not new_lmem_mode) else ''}{operand_address}]"
                )
                var.instr_pseudo_refer.append(pd_instr)
                data_addr_shift_flag.append(False)

        instr.reset()
        instr |= (FUNC_DATA_READ.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
        instr |= (FixedBitSet(ADDR_WIDTH_SZ, allocated_address).to_ulong() << OPCODE_WIDTH_SZ)
        instr |= OP_IM.to_ulong()

        var.instructions.append(instr.copy())

        pd_instr = f"read data #{allocated_address}"
        var.instr_pseudo_refer.append(pd_instr)
        data_addr_shift_flag.append(True)

    elif func.type in (FFType.Lin, FFType.Quad, FFType.Potts, FFType.QuboQ):
        if only_gl_mode and func.type in (FFType.Potts, FFType.QuboQ):
            load_label_instr = FixedBitSet(INSTR_WIDTH_SZ)

            host_var = variables[host_var_id]
            # LOAD_LABEL is executed by the host variable's own pack, so its label
            # should be addressed by local VID in the current block.
            load_addr = host_var.global_vid if new_lmem_mode else host_var.local_vid

            load_label_instr |= (FUNC_CTRL_LOAD_LABEL.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
            load_label_instr |= (FixedBitSet(ADDR_WIDTH_SZ, load_addr).to_ulong() << OPCODE_WIDTH_SZ)
            load_label_instr |= OP_CTRL.to_ulong()

            var.instructions.append(load_label_instr.copy())
            var.instr_pseudo_refer.append(f"load label {load_addr}")
            data_addr_shift_flag.append(False)

        if func.type == FFType.Lin:
            instr |= (FUNC_SMOOTH_L.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
        elif func.type == FFType.Quad:
            instr |= (FUNC_SMOOTH_Q.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))

        weighted_pair_factor = is_weighted_pair_factor(func)
        if func.type == FFType.Potts:
            if weighted_pair_factor:
                instr |= (FUNC_SMOOTH_P_BIN.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
            else:
                instr |= (FUNC_SMOOTH_P.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
        elif func.type == FFType.QuboQ:
            if weighted_pair_factor:
                instr |= (FUNC_SMOOTH_QUBO_BIN.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
            else:
                instr |= (FUNC_SMOOTH_QUBO.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))

        assert len(func.args) == 1
        dependent_var = func.args[0]

        if new_lmem_mode:
            operand_address = variables[dependent_var].global_vid
        elif variables[dependent_var].partition != variables[host_var_id].partition:
            assert variables[dependent_var].is_global
            operand_address = variables[dependent_var].global_vid
            if not new_lmem_mode:
                instr |= (1 << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ - 1))
        else:
            operand_address = variables[dependent_var].local_vid

        instr |= (FixedBitSet(ADDR_WIDTH_SZ, operand_address).to_ulong() << OPCODE_WIDTH_SZ)
        instr |= OP_IM.to_ulong()

        var.instructions.append(instr.copy())

        if func.type == FFType.Lin:
            pd_instr = "lin "
        elif func.type == FFType.Quad:
            pd_instr = "quad "
        elif func.type == FFType.Potts:
            pd_instr = "potts.bin " if weighted_pair_factor else "potts "
        else:
            pd_instr = f"quboq.bin({func.factor_param}) " if weighted_pair_factor else f"quboq({func.factor_param}) "

        pd_instr += f"{'G' if (variables[dependent_var].partition != variables[host_var_id].partition and not new_lmem_mode) else ''}{operand_address}"
        if not only_gl_mode:
            pd_instr += " $"
        var.instr_pseudo_refer.append(pd_instr)
        data_addr_shift_flag.append(False)

        if weighted_pair_factor:
            cond_read_instr = FixedBitSet(INSTR_WIDTH_SZ)
            cond_read_instr |= (FUNC_DATA_READ_COND.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
            cond_read_instr |= (FixedBitSet(ADDR_WIDTH_SZ, base_data_addr).to_ulong() << OPCODE_WIDTH_SZ)
            cond_read_instr |= OP_IM.to_ulong()

            var.instructions.append(cond_read_instr.copy())
            var.instr_pseudo_refer.append(f"read weight #{base_data_addr} if bin=1")
            data_addr_shift_flag.append(False)

    elif func.type == FFType.CNF:
        if len(func.cnf_unsat_bits) != len(func.cnf_ordered_vars):
            raise RuntimeError(
                f"CNF metadata mismatch at host var {host_var_id}: "
                f"bits={func.cnf_unsat_bits}, vars={func.cnf_ordered_vars}"
            )

        if len(func.cnf_is_host_lit) != len(func.cnf_ordered_vars):
            raise RuntimeError(
                f"CNF host-literal metadata mismatch at host var {host_var_id}: "
                f"host_mask={func.cnf_is_host_lit}, vars={func.cnf_ordered_vars}"
            )

        for bit_ch, dependent_var, is_host_lit in zip(func.cnf_unsat_bits, func.cnf_ordered_vars, func.cnf_is_host_lit):
            instr.reset()

            if is_host_lit:
                if bit_ch == "0":
                    instr |= (FUNC_FTMP_AND_NCL.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                    pd_instr = "ftmp &= !CL"
                else:
                    instr |= (FUNC_FTMP_AND_CL.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                    pd_instr = "ftmp &= CL"

                instr |= OP_IM.to_ulong()
                var.instructions.append(instr.copy())
                var.instr_pseudo_refer.append(pd_instr)
                data_addr_shift_flag.append(False)
            else:
                if bit_ch == "0":
                    instr |= (FUNC_FTMP_AND_NL.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                    pd_op = "ftmp &= !L["
                else:
                    instr |= (FUNC_FTMP_AND_L.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                    pd_op = "ftmp &= L["

                if new_lmem_mode:
                    operand_address = variables[dependent_var].global_vid
                elif variables[dependent_var].partition != variables[host_var_id].partition:
                    assert variables[dependent_var].is_global
                    operand_address = variables[dependent_var].global_vid
                    if not new_lmem_mode:
                        instr |= (1 << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ - 1))
                else:
                    operand_address = variables[dependent_var].local_vid

                instr |= (FixedBitSet(ADDR_WIDTH_SZ, operand_address).to_ulong() << OPCODE_WIDTH_SZ)
                instr |= OP_IM.to_ulong()

                var.instructions.append(instr.copy())
                var.instr_pseudo_refer.append(
                    pd_op +
                    f"{'G' if (variables[dependent_var].partition != variables[host_var_id].partition and not new_lmem_mode) else ''}{operand_address}]"
                )
                data_addr_shift_flag.append(False)

        relay_instr = FixedBitSet(INSTR_WIDTH_SZ)
        relay_instr |= (FUNC_CTRL_FTMP_RELAY.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
        relay_instr |= OP_CTRL.to_ulong()
        var.instructions.append(relay_instr.copy())
        var.instr_pseudo_refer.append("ftmp relay")
        data_addr_shift_flag.append(False)


def generate_instructions() -> None:
    only_gl_mode = int(config_map.get("ONLY_GL_MODE", 0)) == 1
    new_lmem_mode = _new_lmem_compiler_enabled()
    for block in blocks:
        for i in range(len(block.local_vid_mapto_global_vid)):
            global_vid = block.local_vid_mapto_global_vid[i]
            tgt, ph, idx = block.local_vid_mapto_pack[i]
            _pack_ref = block.detailed_partition[tgt][ph][idx]
            var = variables[global_vid]

            var.instructions.clear()
            var.instr_pseudo_refer.clear()

            data_addr_shift_flag: list[bool] = []

            label_num = var.num_labels
            batch_num = getBatchNum(label_num)
            final_finish_func = getFinalFinishFunc(label_num)
            address_interval = _pack_ref.pack_occupy_data

            for func in var.functions:
                generateMachineCode(func, global_vid, func.post_dmap_daddr, data_addr_shift_flag, only_gl_mode)

            if only_gl_mode:
                var.instruction_size_one_batch = len(var.instructions)
                continue

            instr = FixedBitSet(INSTR_WIDTH_SZ)
            if batch_num > 1:
                instr |= (FUNC_CTRL_BATCH_FINISH.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
            else:
                instr |= (final_finish_func.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))

            back_addr = var.global_vid if new_lmem_mode else var.local_vid
            instr |= (FixedBitSet(ADDR_WIDTH_SZ, back_addr).to_ulong() << OPCODE_WIDTH_SZ)
            instr |= OP_CTRL.to_ulong()
            var.instructions.append(instr.copy())

            if batch_num > 1:
                var.instr_pseudo_refer.append(f"batch fin v{back_addr}")
            else:
                if label_num % 2 == 1:
                    var.instr_pseudo_refer.append(f"all fin lackone v{back_addr}")
                else:
                    var.instr_pseudo_refer.append(f"all fin v{back_addr}")

            var.instruction_size_one_batch = len(var.instructions)
            a_batch_of_instr = [instr_item.copy() for instr_item in var.instructions]
            a_batch_of_pd = list(var.instr_pseudo_refer)
            a_batch_data_addr_shift_flag = list(data_addr_shift_flag)
            a_batch_data_addr_shift_flag.append(False)

            for batch_idx in range(1, batch_num):
                for j in range(len(a_batch_of_instr)):
                    instr_copy = a_batch_of_instr[j].copy()
                    pd_instr = a_batch_of_pd[j]

                    if a_batch_data_addr_shift_flag[j]:
                        old_addr = (instr_copy.to_ulong() >> OPCODE_WIDTH_SZ) & ((1 << ADDR_WIDTH_SZ) - 1)
                        new_addr = old_addr + address_interval * batch_idx
                        instr_copy &= ~(((1 << ADDR_WIDTH_SZ) - 1) << OPCODE_WIDTH_SZ)
                        instr_copy |= (FixedBitSet(ADDR_WIDTH_SZ, new_addr).to_ulong() << OPCODE_WIDTH_SZ)
                        pd_instr = f"read data #{new_addr}"

                    is_last_batch = batch_idx == batch_num - 1
                    is_batch_finish_instr = j == len(a_batch_of_instr) - 1
                    if is_last_batch and is_batch_finish_instr:
                        instr_copy &= ~(((1 << FUNC_WIDTH_SZ) - 1) << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                        instr_copy |= (final_finish_func.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                        if label_num % 2 == 1:
                            pd_instr = f"all fin lackone v{back_addr}"
                        else:
                            pd_instr = f"all fin v{back_addr}"

                    var.instructions.append(instr_copy)
                    var.instr_pseudo_refer.append(pd_instr)


def packs_load_bit_data(variables, blocks, datamem_content) -> None:
    for block in blocks:
        for i in range(len(block.local_vid_mapto_global_vid)):
            local_vid = i
            global_vid = block.local_vid_mapto_global_vid[i]
            pack_tgt, pack_ph, pack_idx = block.local_vid_mapto_pack[i]
            pack_ref = block.detailed_partition[pack_tgt][pack_ph][pack_idx]
            var = variables[global_vid]
            if var.local_vid != pack_ref.local_vid:
                print(
                    "Mismathch local_vid: "
                    f"var.local_vid={var.local_vid}, "
                    f"pack_ref.local_vid={pack_ref.local_vid}, "
                    f"global_vid={global_vid}"
                )
            assert var.local_vid == pack_ref.local_vid

            for j in range(len(var.instructions)):
                source_instr = var.instructions[j]
                pack_ref.instructions.append(source_instr.copy())
                pack_ref.instr_pseudo_refer.append(var.instr_pseudo_refer[j])

            for j in range(len(var.functions)):
                func = var.functions[j]
                if func.type == FFType.Data:
                    data_id = func.data_id
                    assert data_id == datamem_content[data_id].data_id
                    data_size = len(datamem_content[data_id].data)

                    change_ptr_freq = 1
                    for i_arg in range(len(func.args)):
                        varid = func.args[i_arg]
                        if varid > var.id:
                            size = variables[varid].num_labels
                            change_ptr_freq *= size

                    data_target_by_label: list[list[FixedBitSet]] = [[] for _ in range(var.num_labels)]
                    data_real_refer_by_label: list[list[str]] = [[] for _ in range(var.num_labels)]

                    cnt = 0
                    ptr = 0
                    for d in range(data_size):
                        data_entry = _encode_scalar_data_entry(datamem_content[data_id].data[d], var.accumulation_mode)

                        data_target_by_label[ptr].append(data_entry)
                        data_real_refer_by_label[ptr].append(
                            f"DPT#{data_id}[{d}] {datamem_content[data_id].data[d]:.6f}"
                        )

                        cnt += 1
                        if cnt == change_ptr_freq:
                            cnt = 0
                            ptr += 1
                        if ptr == var.num_labels:
                            ptr = 0

                    for k in range(var.num_labels):
                        if k % 2 == 0:
                            pack_ref.data_0.extend(data_target_by_label[k])
                            pack_ref.data_0_real_refer.extend(data_real_refer_by_label[k])
                        else:
                            pack_ref.data_1.extend(data_target_by_label[k])
                            pack_ref.data_1_real_refer.extend(data_real_refer_by_label[k])
                elif is_weighted_pair_factor(func):
                    weight_entry_num = getWeightedFactorDataUsage(func, var.num_labels)
                    encoded_weight = _encode_scalar_data_entry(func.factor_param, var.accumulation_mode)
                    refer_text = f"WGT#{func.type.name} {func.factor_param:.6f}"
                    for _ in range(weight_entry_num):
                        pack_ref.data_0.append(encoded_weight.copy())
                        pack_ref.data_0_real_refer.append(refer_text)
                        pack_ref.data_1.append(encoded_weight.copy())
                        pack_ref.data_1_real_refer.append(refer_text)

            dtt_entry = FixedBitSet(DTT_WIDTH_SZ)
            if var.is_global:
                dtt_entry[DTT_WIDTH_SZ - 1] = 1
                dtt_entry |= var.global_vid
            else:
                dtt_entry = FixedBitSet(DTT_WIDTH_SZ, 0)
            block.dtt.append(dtt_entry)


def output_machine_code(out_dir: str, blocks) -> None:
    dir_prefix = out_dir
    machine_code_path = f"{dir_prefix}/instruction_mem.tmp"
    dtt_path = f"{dir_prefix}/dtt_mem.tmp"
    datamem_path = f"{dir_prefix}/data_mem.tmp"
    metadata_path = f"{dir_prefix}/metadata.tmp"
    label_init_path = f"{dir_prefix}/label_init.tmp"

    label_init_mode = int(_get_config_value("LABEL_INIT_MODE", 0))
    label_init_seed = _get_config_value("LABEL_INIT_SEED", 42)
    label_init_uniform_label = int(_get_config_value("LABEL_INIT_UNIFORM_LABEL", 0))
    llmem_sub_mem_num = int(_get_config_value("LLMEM_SUB_MEM_NUM", 4))
    glmem_sub_mem_num = 16
    new_lmem_mode = _new_lmem_compiler_enabled()
    only_gl_mode = int(config_map.get("ONLY_GL_MODE", 0)) == 1
    label_init_state_file = _get_config_value("LABEL_INIT_STATE_FILE", None)

    new_lmem_phase_field: dict[int, int] = {}
    if new_lmem_mode:
        # For each variable, phase_field points to the first phase that consumes this variable after its update.
        # Search is cyclic across a sweep.
        use_phase_by_var: dict[int, set[int]] = {}
        update_phase_by_var: dict[int, int] = {}
        phase_num_by_block: dict[int, int] = {}

        for block_idx, block in enumerate(blocks):
            phase_num = max(1, block.phase_num)
            phase_num_by_block[block_idx] = phase_num

            for local_vid, global_vid in enumerate(block.local_vid_mapto_global_vid):
                if local_vid < len(block.local_vid_mapto_pack):
                    _, update_phase, _ = block.local_vid_mapto_pack[local_vid]
                    update_phase_by_var[global_vid] = update_phase

            for unit in range(len(block.detailed_partition)):
                for phase in range(len(block.detailed_partition[unit])):
                    for pack in block.detailed_partition[unit][phase]:
                        host_var_id = block.local_vid_mapto_global_vid[pack.local_vid]
                        host_var = variables[host_var_id]
                        for func in host_var.functions:
                            dep_ids = set(func.args)
                            if func.type == FFType.CNF:
                                dep_ids.update(func.cnf_ordered_vars)
                            for dep_var_id in dep_ids:
                                use_phase_by_var.setdefault(dep_var_id, set()).add(phase)

        for var in variables:
            update_phase = update_phase_by_var.get(var.id, max(var.phase, 0))
            phase_num = phase_num_by_block.get(var.partition, 1)
            use_phases = use_phase_by_var.get(var.id, set())

            next_use = update_phase
            for step in range(1, phase_num + 1):
                cand = (update_phase + step) % phase_num
                if cand in use_phases:
                    next_use = cand
                    break
            new_lmem_phase_field[var.id] = next_use

    with open(machine_code_path, "w", encoding="utf-8") as machine_code_file, \
        open(dtt_path, "w", encoding="utf-8") as dtt_file, \
        open(datamem_path, "w", encoding="utf-8") as datamem_file, \
        open(metadata_path, "w", encoding="utf-8") as metadata_file:
        for block_idx, block in enumerate(blocks):
            machine_code_file.write(f"// Block {block_idx}\n")
            for unit in range(len(block.detailed_partition)):
                machine_code_file.write(f"// Unit {unit}\n")
                for phase in range(len(block.detailed_partition[unit])):
                    machine_code_file.write(f"// Phase {phase}")
                    machine_code_file.write(f" [{block.phase_end_pc[phase][unit]}]\n")
                    for pack in block.detailed_partition[unit][phase]:
                        pack_var_id = block.local_vid_mapto_global_vid[pack.local_vid]
                        pack_var = variables[pack_var_id]
                        pack_header = (
                            f"// Pack local_vid={pack.local_vid} "
                            f"var_id={pack_var_id} "
                            f"is_global={1 if pack_var.is_global else 0} "
                        )
                        if pack_var.is_global:
                            pack_header += f"global_vid={pack_var.global_vid} "
                        pack_header += (
                            f"size={pack.pack_size} "
                            f"pc_addr={pack.pack_pc_addr} "
                            f"data_addr={pack.pack_data_addr}"
                        )
                        machine_code_file.write(pack_header + "\n")
                        for ii in range(len(pack.instructions)):
                            machine_code_file.write(pack.instructions[ii].to_string())
                            machine_code_file.write(f"\t\t//{pack.instr_pseudo_refer[ii]}")
                            machine_code_file.write("\n")

                    if not only_gl_mode:
                        ctrl_instr = FixedBitSet(INSTR_WIDTH_SZ)
                        ctrl_instr |= (FUNC_CTRL_PHASE_END.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                        ctrl_instr |= OP_CTRL.to_ulong()
                        machine_code_file.write(ctrl_instr.to_string())
                        machine_code_file.write("\t\t// phase end\n")

                    machine_code_file.write(f"// end of Phase {phase}\n")
                machine_code_file.write(f"// end of Unit {unit}\n")

            dtt_file.write(f"// Block {block_idx}\n")
            dtt_file.write(f"{len(block.dtt)}\n")
            for dtt in block.dtt:
                dtt_file.write(f"{dtt.to_string()}\n")

            datamem_file.write(f"// Block {block_idx}\n")
            for unit in range(len(block.detailed_partition)):
                datamem_file.write(f"// Unit {unit}(0)\n")
                for phase in range(len(block.detailed_partition[unit])):
                    for pack in block.detailed_partition[unit][phase]:
                        for e in range(len(pack.data_0)):
                            datamem_file.write(pack.data_0[e].to_string())
                            datamem_file.write(f"\t\t// {pack.data_0_real_refer[e]}")
                            datamem_file.write("\n")
                datamem_file.write(f"// end of Unit {unit}(0)\n")

                datamem_file.write(f"// Unit {unit}(1)\n")
                for phase in range(len(block.detailed_partition[unit])):
                    for pack in block.detailed_partition[unit][phase]:
                        for e in range(len(pack.data_1)):
                            datamem_file.write(pack.data_1[e].to_string())
                            datamem_file.write(f"\t\t//{pack.data_1_real_refer[e]}")
                            datamem_file.write("\n")
                datamem_file.write(f"// end of Unit {unit}(1)\n")

        metadata_file.write(f"Total Variables: {len(variables)}\n")
        metadata_file.write(f"Total Blocks: {len(blocks)}\n")
        metadata_file.write(f"Total Phases: {blocks[0].phase_num}\n")
        avg_factors, _ = get_variable_update_stats()
        avg_instr = get_hw_avg_instr_per_variable_update(blocks)
        metadata_file.write(f"Avg Factors Per Variable Update: {avg_factors:.6f}\n")
        metadata_file.write(f"Avg Instructions Per Variable Update: {avg_instr:.6f}\n")

        with open(label_init_path, "w", encoding="utf-8") as label_init_file:
            label_init_file.write(f"LABEL_INIT_MODE {label_init_mode}\n")
            label_init_file.write(f"LABEL_INIT_SEED {label_init_seed}\n")
            label_init_file.write(f"LABEL_INIT_UNIFORM_LABEL {label_init_uniform_label}\n")
            label_init_file.write(f"LLMEM_SUB_MEM_NUM {llmem_sub_mem_num}\n")
            label_init_file.write(f"GLMEM_SUB_MEM_NUM {glmem_sub_mem_num}\n")
            label_init_file.write(f"VARIABLE_NUM {len(variables)}\n")
            label_init_file.write(f"NEW_LMEM_ENABLE {1 if new_lmem_mode else 0}\n")
            if label_init_state_file is not None:
                label_init_file.write(f"LABEL_INIT_STATE_FILE {label_init_state_file}\n")
            for var in variables:
                if new_lmem_mode:
                    phase_field = new_lmem_phase_field.get(var.id, max(var.phase, 0)) & 0xFFFF
                    dtt_target = var.global_vid & 0xFFF
                    label_init_file.write(
                        f"VAR {var.id} {var.num_labels} {var.partition} {var.global_vid} "
                        f"{1 if var.is_global else 0} {var.global_vid} {phase_field} {dtt_target} 0 0\n"
                    )
                else:
                    label_init_file.write(
                        f"VAR {var.id} {var.num_labels} {var.partition} {var.local_vid} "
                        f"{1 if var.is_global else 0} {var.global_vid}\n"
                    )

        machine_code_file.write("\n")
        machine_code_file.write("maxpc_entries (not maintained)\n")
        for p in range(blocks[0].phase_num):
            for b in range(len(blocks)):
                last_pc_val = [0, 0, 0, 0]
                last_vid_val = [0, 0, 0, 0]
                pc_entry = FixedBitSet((PC_WIDTH_SZ + VID_WIDTH_SZ) * 4)

                for u in range(4):
                    last_pc_val[u] = blocks[b].phase_end_pc[p][u]
                    if len(blocks[b].detailed_partition[u][p]) == 0:
                        last_vid_val[u] = -1
                    else:
                        last_vid_val[u] = blocks[b].detailed_partition[u][p][-1].local_vid

                    base_bit = (PC_WIDTH_SZ + VID_WIDTH_SZ) * u
                    for bit in range(PC_WIDTH_SZ):
                        pc_entry[base_bit + bit] = (last_pc_val[u] >> bit) & 1
                    for bit in range(VID_WIDTH_SZ):
                        pc_entry[base_bit + PC_WIDTH_SZ + bit] = (last_vid_val[u] >> bit) & 1

                machine_code_file.write(pc_entry.to_string())
                machine_code_file.write("\t\t// ")
                machine_code_file.write(f"Phase {p}, Block {b}: ")
                for u in range(3, -1, -1):
                    machine_code_file.write(f"[U{u}: VID={last_vid_val[u]} PC={last_pc_val[u]}] ")
                machine_code_file.write("\n")


def output_only_gl_factor_machine_code(out_dir: str, variables, factor_assignments) -> None:
    os.makedirs(out_dir, exist_ok=True)

    machine_code_path = f"{out_dir}/instruction_mem.tmp"
    dtt_path = f"{out_dir}/dtt_mem.tmp"
    datamem_path = f"{out_dir}/data_mem.tmp"
    metadata_path = f"{out_dir}/metadata.tmp"
    label_init_path = f"{out_dir}/label_init.tmp"

    block_count = 0
    for var in variables:
        block_count = max(block_count, var.partition + 1)

    # Factor-centric placement: each factor is assigned to one block and one random unit.
    rng = random.Random(233)
    block_units = [[[] for _ in range(4)] for _ in range(block_count)]
    block_local_vid_map = [dict() for _ in range(block_count)]

    # Build a deterministic local VID map for every variable in its partition(block),
    # so label_init and instruction local addressing are consistent.
    vars_by_block: list[list[int]] = [[] for _ in range(block_count)]
    for var in variables:
        if var.partition < 0 or var.partition >= block_count:
            raise RuntimeError(f"Invalid partition for var {var.id}: {var.partition}")
        vars_by_block[var.partition].append(var.id)

    for block_id in range(block_count):
        for local_vid, var_id in enumerate(sorted(vars_by_block[block_id])):
            block_local_vid_map[block_id][var_id] = local_vid
            variables[var_id].local_vid = local_vid

    for host_var_id, parsed_func, factor_vars in factor_assignments:
        host_var = variables[host_var_id]
        block_id = host_var.partition
        unit_id = rng.randrange(0, 4)
        block_units[block_id][unit_id].append((host_var_id, parsed_func, factor_vars))

        if host_var_id not in block_local_vid_map[block_id]:
            raise RuntimeError(
                f"Host var {host_var_id} missing local VID in block {block_id}; "
                "local VID map construction failed"
            )

        for dep_var_id in parsed_func.args:
            if variables[dep_var_id].partition == block_id and dep_var_id not in block_local_vid_map[block_id]:
                raise RuntimeError(
                    f"Dependent var {dep_var_id} missing local VID in block {block_id}; "
                    "local VID map construction failed"
                )

    with open(machine_code_path, "w", encoding="utf-8") as machine_code_file:
        for block_id in range(block_count):
            machine_code_file.write(f"// Block {block_id}\n")
            for unit_id in range(4):
                machine_code_file.write(f"// Unit {unit_id}\n")
                factor_list = block_units[block_id][unit_id]
                for factor_idx, (host_var_id, parsed_func, factor_vars) in enumerate(factor_list):
                    host_local_vid = block_local_vid_map[block_id][host_var_id]
                    machine_code_file.write(
                        f"// Factor {factor_idx} host_var={host_var_id} host_local_vid={host_local_vid} "
                        f"type={parsed_func.type.name} arity={len(factor_vars)}\n"
                    )

                    if parsed_func.type not in (FFType.Potts, FFType.QuboQ):
                        raise RuntimeError(
                            f"only_gl factor-centric emitter currently supports Potts/QuboQ, got {parsed_func.type.name}"
                        )

                    if len(parsed_func.args) != 1:
                        raise RuntimeError(
                            f"only_gl factor expected one dependent arg after host projection, got {len(parsed_func.args)}"
                        )

                    load_instr = FixedBitSet(INSTR_WIDTH_SZ)
                    load_instr |= (FUNC_CTRL_LOAD_LABEL.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                    load_instr |= (FixedBitSet(ADDR_WIDTH_SZ, host_local_vid).to_ulong() << OPCODE_WIDTH_SZ)
                    load_instr |= OP_CTRL.to_ulong()
                    machine_code_file.write(load_instr.to_string())
                    machine_code_file.write(f"\t\t//load label {host_local_vid}\n")

                    dep_var_id = parsed_func.args[0]
                    dep_var = variables[dep_var_id]

                    imm_instr = FixedBitSet(INSTR_WIDTH_SZ)
                    weighted_pair_factor = is_weighted_pair_factor(parsed_func)
                    if parsed_func.type == FFType.Potts:
                        imm_instr |= (
                            (FUNC_SMOOTH_P_BIN if weighted_pair_factor else FUNC_SMOOTH_P).to_ulong()
                            << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ)
                        )
                        pseudo = "potts.bin " if weighted_pair_factor else "potts "
                    else:
                        imm_instr |= (
                            (FUNC_SMOOTH_QUBO_BIN if weighted_pair_factor else FUNC_SMOOTH_QUBO).to_ulong()
                            << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ)
                        )
                        pseudo = f"quboq.bin({parsed_func.factor_param}) " if weighted_pair_factor else f"quboq({parsed_func.factor_param}) "

                    if dep_var.partition == block_id:
                        dep_addr = block_local_vid_map[block_id][dep_var_id]
                        pseudo += f"{dep_addr}"
                    else:
                        if not dep_var.is_global:
                            raise RuntimeError(
                                f"Cross-partition dependent var {dep_var_id} must be marked global in only_gl mode"
                            )
                        dep_addr = dep_var.global_vid
                        imm_instr |= (1 << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ - 1))
                        pseudo += f"G{dep_addr}"

                    imm_instr |= (FixedBitSet(ADDR_WIDTH_SZ, dep_addr).to_ulong() << OPCODE_WIDTH_SZ)
                    imm_instr |= OP_IM.to_ulong()
                    machine_code_file.write(imm_instr.to_string())
                    machine_code_file.write(f"\t\t//{pseudo}\n")

                if len(factor_list) > 0:
                    ge_finish_instr = FixedBitSet(INSTR_WIDTH_SZ)
                    ge_finish_instr |= (FUNC_CTRL_GE_FINISH.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                    ge_finish_instr |= OP_CTRL.to_ulong()
                    machine_code_file.write(ge_finish_instr.to_string())
                    machine_code_file.write("\t\t//ge finish\n")

                phase_end_instr = FixedBitSet(INSTR_WIDTH_SZ)
                phase_end_instr |= (FUNC_CTRL_PHASE_END.to_ulong() << (ADDR_WIDTH_SZ + OPCODE_WIDTH_SZ))
                phase_end_instr |= OP_CTRL.to_ulong()
                machine_code_file.write(phase_end_instr.to_string())
                machine_code_file.write("\t\t//phase end\n")

                machine_code_file.write(f"// end of Unit {unit_id}\n")

        machine_code_file.write("\n")
        machine_code_file.write("maxpc_entries (not maintained)\n")

    with open(dtt_path, "w", encoding="utf-8") as dtt_file:
        for block_id in range(block_count):
            dtt_file.write(f"// Block {block_id}\n")
            dtt_file.write("0\n")

    with open(datamem_path, "w", encoding="utf-8") as datamem_file:
        for block_id in range(block_count):
            datamem_file.write(f"// Block {block_id}\n")
            for unit_id in range(4):
                datamem_file.write(f"// Unit {unit_id}(0)\n")
                datamem_file.write(f"// end of Unit {unit_id}(0)\n")
                datamem_file.write(f"// Unit {unit_id}(1)\n")
                datamem_file.write(f"// end of Unit {unit_id}(1)\n")

    with open(metadata_path, "w", encoding="utf-8") as metadata_file:
        metadata_file.write(f"Total Variables: {len(variables)}\n")
        metadata_file.write(f"Total Blocks: {block_count}\n")
        metadata_file.write("Total Phases: 1\n")
        avg_factors, avg_instr = get_variable_update_stats()
        metadata_file.write(f"Avg Factors Per Variable Update: {avg_factors:.6f}\n")
        metadata_file.write(f"Avg Instructions Per Variable Update: {avg_instr:.6f}\n")
        metadata_file.write(f"Total Factors: {len(factor_assignments)}\n")
        metadata_file.write("ONLY_GL_FACTOR_CENTRIC: 1\n")

    label_init_mode = int(_get_config_value("LABEL_INIT_MODE", 0))
    label_init_seed = _get_config_value("LABEL_INIT_SEED", 42)
    label_init_uniform_label = int(_get_config_value("LABEL_INIT_UNIFORM_LABEL", 0))
    llmem_sub_mem_num = int(_get_config_value("LLMEM_SUB_MEM_NUM", 4))
    glmem_sub_mem_num = 16
    label_init_state_file = _get_config_value("LABEL_INIT_STATE_FILE", None)

    with open(label_init_path, "w", encoding="utf-8") as label_init_file:
        label_init_file.write(f"LABEL_INIT_MODE {label_init_mode}\n")
        label_init_file.write(f"LABEL_INIT_SEED {label_init_seed}\n")
        label_init_file.write(f"LABEL_INIT_UNIFORM_LABEL {label_init_uniform_label}\n")
        label_init_file.write(f"LLMEM_SUB_MEM_NUM {llmem_sub_mem_num}\n")
        label_init_file.write(f"GLMEM_SUB_MEM_NUM {glmem_sub_mem_num}\n")
        label_init_file.write(f"VARIABLE_NUM {len(variables)}\n")
        if label_init_state_file is not None:
            label_init_file.write(f"LABEL_INIT_STATE_FILE {label_init_state_file}\n")
        for var in variables:
            label_init_file.write(
                f"VAR {var.id} {var.num_labels} {var.partition} {var.local_vid} "
                f"{1 if var.is_global else 0} {var.global_vid}\n"
            )
