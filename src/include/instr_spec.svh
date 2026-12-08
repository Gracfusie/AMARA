`ifdef AMARA_WIDE_ADDRESS
`define INSTR_WIDTH 21
`define ID_R_OPR_L      16
`define ID_R_OPR_H      19
`define ID_IM_FUNC_L    16
`define ID_IM_FUNC_H    20
`define ID_ADDR_H       15
`define IADDR_WIDTH     14
`else
`define INSTR_WIDTH 20
`define ID_R_OPR_L      15
`define ID_R_OPR_H      18
`define ID_IM_FUNC_L    15
`define ID_IM_FUNC_H    19
`define ID_ADDR_H       14
`define IADDR_WIDTH     13
`endif

// opcode 2bit
`define ID_OP_L     0
`define ID_OP_H     1
`define OP_R        2'b00 // intermediate operation (reg)
`define OP_IM       2'b01 // immediate accumulation operation
`define OP_CTRL     2'b11 // control operation

// The operand address starts immediately after the opcode.
`define ID_ADDR_L       2

`define FUNC_DATA       5'b10000
`define FUNC_DATA_COND  5'b10001
`define FUNC_SMOOTH_L   5'b00000
`define FUNC_SMOOTH_Q   5'b00001
`define FUNC_SMOOTH_P   5'b00010
`define FUNC_QUBO       5'b00011
`define FUNC_FTMP_AND_L  5'b01011
`define FUNC_FTMP_AND_NL 5'b01100
`define FUNC_FTMP_AND_CL 5'b01110
`define FUNC_FTMP_AND_NCL 5'b01111
`define FUNC_SMOOTH_P_B 5'b00110
`define FUNC_QUBO_B     5'b00111

`define FUNC_CTRL_BATCH_FINISH  5'b01000
`define FUNC_CTRL_ALL_FINISH    5'b01001
`define FUNC_CTRL_ALL_FINISH_L  5'b01101
`define FUNC_CTRL_PHASE_END     5'b01010
`define FUNC_CTRL_GE_FINISH     5'b01011
`define FUNC_CTRL_FTMP_RELAY    5'b11000
`define FUNC_CTRL_LOAD_LABEL    5'b11001

// Interface for Smooth Unit
`define SModel_WIDTH 2
`define LinM 2'b00
`define TQuadM 2'b01
`define PottsM 2'b10

// Define NEW_LMEM explicitly in the build when using 38-bit local-label entries.
// `define DTTMEM_ISOLATION 1