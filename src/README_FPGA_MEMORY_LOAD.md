# FPGA Memory Load Interface

This document specifies the top-level memory-load interface used by `GGG_fpga_top` in FPGA workflow.

## Enable Condition

Compile with macro `FPGA_WORKFLOW` enabled.

## Top-Level Signals

`GGG_fpga_top` exposes one unified memory-mapped interface:

- `mem_req` (input): request valid for one transaction.
- `mem_we` (input): write enable. `1` = write, `0` = read.
- `mem_addr[23:0]` (input): encoded memory address.
- `mem_wdata[31:0]` (input): write data.
- `mem_rvalid` (output): read data valid.
- `mem_rdata[31:0]` (output): read data.

Clock/reset:

- `clk`: primary clock.
- `clk_2x`: optional fast BRAM clock when BRAM wrappers are configured with `BRAM_USE_CLK2X=1`.
- `rst`: active-high reset.

## Transaction Rules

- Write:
  - Drive `mem_req=1`, `mem_we=1`, valid `mem_addr`, valid `mem_wdata` for at least one `clk` cycle.
- Read:
  - Drive `mem_req=1`, `mem_we=0`, valid `mem_addr` for at least one `clk` cycle.
  - Deassert `mem_req` after request issue.
  - Wait until `mem_rvalid=1`, then sample `mem_rdata`.

## Address Space Layout

Address width is 24 bits (`mem_addr[23:0]`).

- `mem_addr[23:22]`: memory type
- `mem_addr[21:18]`: block index
- `mem_addr[17:14]`: unit index
- `mem_addr[13:12]`: lane index (used by DMEM)
- `mem_addr[13:0]`: offset/address inside selected memory

### Memory Type Encoding

- `2'b00`: GLMEM
- `2'b01`: LLMEM
- `2'b10`: DMEM
- `2'b11`: IROM

## Effective Data Width by Memory Type

- GLMEM: low 8 bits of `mem_wdata/mem_rdata` used.
- LLMEM: low 8 bits used.
- DMEM: low 16 bits used for the selected lane.
- IROM: low 20 bits used.

Unused upper bits are ignored on write and returned as zero on read.

## Mapping Notes

- `block` must be `< B`.
- `unit` must be `< U` for DMEM/IROM.
- `lane` must be `< N` for DMEM.
- Out-of-range block/unit/lane requests are ignored and no valid read response is guaranteed.
