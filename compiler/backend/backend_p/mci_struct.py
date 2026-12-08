from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import TextIO

from .bitset_utils import FixedBitSet


INSTR_WIDTH_SZ = 20
OPCODE_WIDTH_SZ = 2
FUNC_WIDTH_SZ = 5
ADDR_WIDTH_SZ = 13
INSTR_EXT_WIDTH_SZ = INSTR_WIDTH_SZ + 10 + 1
DTT_WIDTH_SZ = 1 + 12
DATA_WIDTH_SZ = 16

PC_WIDTH_SZ = 14
VID_WIDTH_SZ = 10


OP_IM = FixedBitSet(OPCODE_WIDTH_SZ, 0b01)
OP_REG = FixedBitSet(OPCODE_WIDTH_SZ, 0b00)
OP_CTRL = FixedBitSet(OPCODE_WIDTH_SZ, 0b11)

FUNC_DATA_READ = FixedBitSet(FUNC_WIDTH_SZ, 0b10000)
FUNC_DATA_READ_COND = FixedBitSet(FUNC_WIDTH_SZ, 0b10001)

FUNC_SMOOTH_L = FixedBitSet(FUNC_WIDTH_SZ, 0b00000)
FUNC_SMOOTH_Q = FixedBitSet(FUNC_WIDTH_SZ, 0b00001)
FUNC_SMOOTH_P = FixedBitSet(FUNC_WIDTH_SZ, 0b00010)
FUNC_SMOOTH_QUBO = FixedBitSet(FUNC_WIDTH_SZ, 0b00011)
FUNC_FTMP_AND_L = FixedBitSet(FUNC_WIDTH_SZ, 0b01011)
FUNC_FTMP_AND_NL = FixedBitSet(FUNC_WIDTH_SZ, 0b01100)
FUNC_FTMP_AND_CL = FixedBitSet(FUNC_WIDTH_SZ, 0b01110)
FUNC_FTMP_AND_NCL = FixedBitSet(FUNC_WIDTH_SZ, 0b01111)
FUNC_SMOOTH_P_BIN = FixedBitSet(FUNC_WIDTH_SZ, 0b00110)
FUNC_SMOOTH_QUBO_BIN = FixedBitSet(FUNC_WIDTH_SZ, 0b00111)


FUNC_CTRL_BATCH_FINISH = FixedBitSet(FUNC_WIDTH_SZ, 0b01000)
FUNC_CTRL_ALL_FINISH = FixedBitSet(FUNC_WIDTH_SZ, 0b01001)
FUNC_CTRL_ALL_FINISH_L = FixedBitSet(FUNC_WIDTH_SZ, 0b01101)
FUNC_CTRL_PHASE_END = FixedBitSet(FUNC_WIDTH_SZ, 0b01010)
FUNC_CTRL_GE_FINISH = FixedBitSet(FUNC_WIDTH_SZ, 0b01011)
FUNC_CTRL_FTMP_RELAY = FixedBitSet(FUNC_WIDTH_SZ, 0b11000)
FUNC_CTRL_LOAD_LABEL = FixedBitSet(FUNC_WIDTH_SZ, 0b11001)


config_map: dict[str, int] = {}
str_config_map: dict[str, str] = {}


def read_from_config(config_stream: TextIO) -> None:
    for line in config_stream:
        tokens = line.strip().split()
        if len(tokens) >= 3 and tokens[1] == "=":
            try:
                config_map[tokens[0]] = int(tokens[2])
            except ValueError:
                # Non-integer value: store as string (e.g. file paths)
                str_config_map[tokens[0]] = tokens[2]

    print("Read Config: ")
    for key in sorted(config_map.keys()):
        print(f"{key} = {config_map[key]}")
    for key in sorted(str_config_map.keys()):
        print(f"{key} = {str_config_map[key]}")


class FFType(Enum):
    Data = 0
    Lin = 1
    Potts = 2
    Quad = 3
    QuboQ = 4
    CNF = 5


@dataclass
class FactorFunction:
    type: FFType = FFType.Data
    args: list[int] = field(default_factory=list)
    data_id: int = 0
    factor_param: float = 0.0
    post_dmap_daddr: int = 0
    cnf_unsat_bits: str = ""
    cnf_ordered_vars: list[int] = field(default_factory=list)
    cnf_is_host_lit: list[bool] = field(default_factory=list)


@dataclass
class Variable:
    id: int = 0
    num_labels: int = 0
    accumulation_mode: bool = True
    functions: list[FactorFunction] = field(default_factory=list)

    dependency_edge: list[tuple[int, int]] = field(default_factory=list)
    instr_overhead: int = 0

    phase: int = -1
    partition: int = -1

    local_vid: int = 0
    is_global: bool = False
    global_vid: int = 0

    instruction_size_one_batch: int = 0
    instructions: list[FixedBitSet] = field(default_factory=list)
    instr_pseudo_refer: list[str] = field(default_factory=list)


@dataclass
class DataMemVec:
    data_id: int = 0
    data: list[float] = field(default_factory=list)
    inline_data: bool = False


@dataclass
class Aggregation:
    single_unit_num: int = 0
    coloring_num: int = 0
    datamem_ptr: int = 0
    volume: int = 0
    instr_mem: list[list[FixedBitSet]] = field(default_factory=list)
    dtt_mem: list[FixedBitSet] = field(default_factory=list)
    data_mem: list[list[FixedBitSet]] = field(default_factory=list)
    instr_pseudo_refer: list[list[str]] = field(default_factory=list)
    data_real_refer: list[list[float]] = field(default_factory=list)


@dataclass
class Pack:
    local_vid: int = 0
    pack_size: int = 0

    pack_occupy_cycle: int = 0
    instructions: list[FixedBitSet] = field(default_factory=list)
    instr_pseudo_refer: list[str] = field(default_factory=list)
    pack_pc_addr: int = 0

    data_0: list[FixedBitSet] = field(default_factory=list)
    data_0_real_refer: list[str] = field(default_factory=list)
    data_1: list[FixedBitSet] = field(default_factory=list)
    data_1_real_refer: list[str] = field(default_factory=list)

    pack_data_addr: int = 0
    pack_occupy_data: int = 0


@dataclass
class Block:
    detailed_partition: list[list[list[Pack]]] = field(default_factory=list)

    local_vid_mapto_global_vid: list[int] = field(default_factory=list)
    local_vid_mapto_pack: list[tuple[int, int, int]] = field(default_factory=list)
    dtt: list[FixedBitSet] = field(default_factory=list)
    buffer_var_id: list[list[int]] = field(default_factory=list)
    phase_end_pc: list[list[int]] = field(default_factory=list)
    phase_num: int = 0
    variable_num: int = 0


variables: list[Variable] = []
datamem_content: list[DataMemVec] = []
aggregations: list[Aggregation] = []
blocks: list[Block] = []
