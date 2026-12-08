// Lightweight blackbox models for DC to prevent BRAM arrays from exploding into FFs.

(* black_box *)
module fpga_sp_bram #(
    parameter ADDR_WIDTH = 8,
    parameter DATA_WIDTH = 32,
    parameter MEM_SIZE = 1 << ADDR_WIDTH,
    parameter bit USE_CLK2X = 1'b0
) (
    input  logic clk,
    input  logic clk_2x,
    input  logic rst,
    input  logic en,
    input  logic we,
    input  logic [ADDR_WIDTH-1:0] addr,
    input  logic [DATA_WIDTH-1:0] din,
    output logic [DATA_WIDTH-1:0] dout
);
endmodule

(* black_box *)
module fpga_tdp_bram #(
    parameter ADDR_WIDTH = 8,
    parameter DATA_WIDTH = 32,
    parameter MEM_SIZE = 1 << ADDR_WIDTH,
    parameter bit USE_CLK2X = 1'b0
) (
    input  logic clk,
    input  logic clk_2x,
    input  logic en,
    input  logic we,
    input  logic [ADDR_WIDTH-1:0] w_addr,
    input  logic [DATA_WIDTH-1:0] w_data,
    input  logic re,
    input  logic [ADDR_WIDTH-1:0] r_addr,
    output logic [DATA_WIDTH-1:0] r_data
);
endmodule
