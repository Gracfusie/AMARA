## Build workflow

See the repository-root `README.md` for the maintained GGIR, machine-code,
RTL-simulation, software-simulation, and synthesis commands. The Python backend
writes temporary memory images to `compiler/backend_gen/<application>/` and
RTL-loadable HEX files to `sim/hex/<application>/`.

## Hardware Interface

### Configuration CSR

Below are the CSRs (configuration registers) in the design that currently require external initialization
or write-in. Each entry lists the signal name, the module where it lives, the TODO comment found in the
Verilog source, and an example how the testbench currently sets it (hierarchical access).

- `comb_flag_csr [0:B-1]` (type: `logic [U-1:0] comb_flag_csr [0:B-1]`) — defined in [src/scheduler/top_scheduler.sv](src/scheduler/top_scheduler.sv#L36-L41).
	- Verilog TODO: "TODO: the write-in of comb_flag csr." (see file)
	- Purpose: provide per-block combination flags to `energy_scheduler` / `variable_block`.
	- Example TB init (shown in [the Verilator testbench](../sim/ae_tb.sv)):

```systemverilog
initial begin
	for (int b = 0; b < B; b++) begin
		dut.inst_top_scheduler.comb_flag_csr[b] = 4'b0;
	end
end
```

- `phase_number_csr` (type: `logic [LOG_MAX_PHASE_NUM-1:0] phase_number_csr`) — defined in [src/scheduler/top_scheduler.sv](src/scheduler/top_scheduler.sv#L36-L41).
	- Verilog TODO: "TODO: the write-in of phase_number csr." (see file)
	- Purpose: number of phases for scheduler phase rotation.
	- Example TB init: `dut.inst_top_scheduler.phase_number_csr = 4'd3;` ([the Verilator testbench](../sim/ae_tb.sv)).

- Per-`variable_unit` CSRs (defined in [src/energy/variable_unit.sv](src/energy/variable_unit.sv#L48-L55)):
	- `csr_batch_size` (label-width)
	- `csr_batch_mask` (2 bits)
	- `csr_batch_offset` (2 bits)
	- `csr_label_id [0:SINGLE_UNIT_NUM-1]`
	- Verilog TODOs near these registers: "TODO: setup input port to write in the csr register." and
		"TODO: can set 'energy unit forbidden' state along with csr registers." (see file)
	- Purpose: control per-unit batching/offset behavior and the label mapping used by the energy unit.
	- Suggested TB access (hierarchical):

```systemverilog
// example for block 0, unit 0
dut.gen_block[0].inst_cu.gen_variable_unit[0].energy_pair.csr_batch_size = 8'd4;
dut.gen_block[0].inst_cu.gen_variable_unit[0].energy_pair.csr_batch_mask = 2'b01;
```

Notes:

- The Verilog TODO comments indicate these CSRs currently have no dedicated write port; the testbench
	uses hierarchical assignment to initialize them (see [the Verilator testbench](../sim/ae_tb.sv)).
- Other configuration-like signals exist (for example in sampler/gumbel modules: `t_coeff_config`,
	`max_config`, `batch_offset_config`, `batch_mask_config`) and are marked `/* verilator public */`,
	but they do not carry explicit `TODO` comments about write-in in the RTL.

### Memory

- Data Memory, for block ->variable unit,x4 ->single label unit,x2
- Instruction Memory, for block ->variable unit,x4
- Dependence Target Table, for 

## Computation Supported by ALU

Operation stage is implemented by two parts:

- `process_op_c.sv`: control-path ALU (offset/address/current-label generation)
- `process_op_n.sv` + `smooth_unit.sv`: data-path ALU (pairwise smooth cost)

### 1. Offset / Address Arithmetic (`process_op_c`)

#### 1.1 Offset update (`OP_R` path)

When `is_regoffset_in=1`, ALU updates `offset_reg` using

$$
offset\_next = offset\_base \times ropr + fetched\_label
$$

where:

- `ropr = func[3:0]`
- `fetched_label = fetched_in`
- `offset_base = (offset_clear_flag_reg ? 0 : offset_reg)`

This corresponds to mixed-radix offset accumulation for label tuple addressing.

#### 1.2 Data address formation (`OP_IM + FUNC_DATA` path)

When `is_read_in=1`, ALU forms data memory address by

$$
offset\_next = offset\_reg + read\_base\_address
$$

and writes it back to `offset_reg` (also exported as `offset_out`).

#### 1.3 Offset clear timing behavior

- `offset_clear_flag_reg` is set to `1` after a read op (`is_read_in`)
- `offset_clear_flag_reg` is cleared to `0` on next reg-offset op (`is_regoffset_in`)

So the first offset-op after a read restarts from zero offset base, instead of reusing complete data address.

### 2. Current Label Generation (`process_op_c`)

ALU keeps `current_label_counter` and updates it with control instructions:

- `batch_up_in=1`: `current_label_counter += batch_size_config`
- `var_clear_in=1`: `current_label_counter = 0`

Then it generates 2-lane candidate labels (`N_NUM=2`) as `current_label_out`:

- lane0/lane1 share high bits from `current_label_counter`
- bit0 is forced as `0` (lane0) / `1` (lane1)
- optional bit1/bit2 overwrite by `batch_mask_config` and `batch_offset_config`

This logic is the Operation-stage label candidate construction used by downstream smooth-cost evaluation.

### 3. Pairwise Smooth Cost ALU (`process_op_n` + `smooth_unit`)

When `is_model_in=1`, ALU computes `penergy_out = smooth_cost(fetched_in, current_label_in, model_type)`.

Model-specific computations:

- **Linear (`model_type=LinM`)**

$$
E = |n - c| \ll 8
$$

- **Truncated Quadratic (`model_type=TQuadM`)**

$$
d = |n-c|,\quad
E = \begin{cases}
d^2 \ll 8, & d < 16\\
16'hFFFF, & d \ge 16
\end{cases}
$$

- **Potts (`model_type=PottsM`)**

$$
E = \begin{cases}
0, & n=c\\
16'h0100, & n\ne c
\end{cases}
$$

When `is_model_in=0`, output is forced to `penergy_out = 0`.

### 4. Notes on precision / scaling

- Smooth outputs are 16-bit unsigned.
- Current implementation scales linear/quadratic/potts base cost by `<< 8` (fixed-point style).
- Truncated quadratic uses a LUT for `0..15` and saturates to `16'hFFFF` for larger distance.

## Instruction Specification of Energy Unit

`src/energy/ctrl_pipeline.sv` supports these instructions and decodes them. In Energy Unit, pipeline stage have 1 (Fetch), 2 (Operation), 3 (Read), 4 (Energy).

### Instruction Format

Format is defined in `src/include/instr_spec.svh`. Tentative length is:

- Width：20 bit
- opcode：2 bit `instruction[1:0]`
- func：5 bit `instruction[19:15]`
- addr/imm：13 bit `instruction[14:2]`


#### 1 `OP_R = 2'b00`：寄存器中间操作（偏移计算类）

- opcode = `OP_R`
- ropr = `func[3:0]`（`func[4]`不参与 `ropr`）reg-shift oprand
- stage 1: Label Fetch using addr
- stage 2: `ALU_OP_OFFSET`，并在 `process_op_c` 中执行偏移更新：`offset = offset * ropr + fetched_label`. target: offset_reg.


#### 2 `OP_IM = 2'b01`：立即数累积/模型操作

default computation for accumulating energy.

##### 2.1 `OP_IM + FUNC_DATA`（数据地址读取基址装载）

- opcode = `OP_IM`
- func = `FUNC_DATA (5'b10000)` - `FUNC_DATA_COND (5'b10001)
- addr = base addr (should add offset)
- stage 3: get data
- stage 4: accumulate

##### 2.2 Pairwise Energy Model

- opcode = `OP_IM`
- func = `FUNC_SMOOTH_L (5'b00000)`linear, `FUNC_SMOOTH_Q (5'b00001)`truncated quadratic, `FUNC_SMOOTH_P (5'b00010)`potts,`FUNC_QUBO (5'b00011)`
- stage 1: Label Fetch using addr
- stage 2: ALU computation
- stage 4: accumulate

##### 2.3 Weighted Potts / QUBO pairwise flow (new)

- opcode = `OP_IM`
- func = `FUNC_SMOOTH_P_B 5'b00110`,`FUNC_QUBO_B 5'b00111`

For `Potts` / `QUBO.Q`, factor is split into two classes by weight:

- **Class A (`weight == 1`)**: single instruction
	- `Potts`: one model op (`FUNC_SMOOTH_P`)
	- `QUBO.Q`: one model op (`FUNC_SMOOTH_QUBO`)

- **Class B (`weight != 1`)**: two instructions
	1. model-binary variant (stage-2 temporary 0/1, similar to ropr-style intermediate)
		 - `Potts`: `FUNC_SMOOTH_P_BIN`
		 - `QUBO.Q`: `FUNC_SMOOTH_QUBO_BIN`
	2. conditional data-read variant
		 - `FUNC_DATA_READ_COND`
		 - behavior: if prior binary result is `1`, read weight from data memory and accumulate

Notes:
- non-unit weighted Potts/QUBO occupies exactly 1 data-memory entry per factor (independent of batch)
- `FUNC_DATA_READ_COND` for that factor always points to the same data-memory address across all batches

##### 2.3 Weighted Pairwise Variant Instructions (new)

- opcode = `OP_IM`
- newly added func encodings:
	- `FUNC_SMOOTH_QUBO (5'b00011)`
	- `FUNC_SMOOTH_P_BIN (5'b00100)`
	- `FUNC_SMOOTH_QUBO_BIN (5'b00101)`
	- `FUNC_DATA_READ_COND (5'b10001)`

Intended use:
- `FUNC_SMOOTH_P_BIN` / `FUNC_SMOOTH_QUBO_BIN`: produce binary 0/1 intermediate for weighted-pair gating
- `FUNC_DATA_READ_COND`: conditional weight read if intermediate is 1

##### 2.4 ftmp Register Operations (new)

- target selection: `func[3] = 1` means operation target is `ftmp_reg`
- `OP_IM` + `FUNC_FTMP_AND_L (5'b01011)`:
	- stage 1: label fetch
	- stage 2: `ftmp = ftmp & label`
- `OP_IM` + `FUNC_FTMP_AND_NL (5'b01100)`:
	- stage 1: label fetch
	- stage 2: `ftmp = ftmp & !label`

#### 3 `OP_CTRL = 2'b11`：控制类操作

##### 3.1 Finish

- opcode = `OP_CTRL`
- func = `FUNC_CTRL_BATCH_FINISH (5'b01000)`, `FUNC_CTRL_ALL_FINISH (5'b01001)`, `FUNC_CTRL_ALL_FINISH_L (5'b01101)
- addr = vid for writeback (same address space as Fetch)

These three ctrl instruction reset the energy accumulator, and then interact (handshake) with sampler.


##### 3.2 `OP_CTRL + FUNC_CTRL_PHASE_END`（阶段结束）

- opcode = `OP_CTRL`
- func = `FUNC_CTRL_PHASE_END (5'b01010)`

- 到 E 级后输出 `energy_buf_phase_end_out=1`
- 不触发 batch/variable finish 的握手有效条件

##### 3.3 `OP_CTRL + FUNC_CTRL_FTMP_RELAY`（ftmp relay）

- opcode = `OP_CTRL`
- func = `FUNC_CTRL_FTMP_RELAY (5'b11000)`
- behavior: relay `ftmp_reg` result to next stage
