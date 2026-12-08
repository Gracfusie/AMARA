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

logic [DATA_WIDTH-1:0] mem [0:MEM_SIZE-1];
wire mem_clk = USE_CLK2X ? clk_2x : clk;

always @(posedge mem_clk) begin
    if (en && we) begin
        mem[w_addr] <= w_data;
    end
end

always @(posedge mem_clk) begin
    if (en && re) begin
        r_data <= mem[r_addr];
    end
    else begin
        r_data <= '0;
    end
end

endmodule
