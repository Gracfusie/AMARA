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

logic [DATA_WIDTH-1:0] mem [0:MEM_SIZE-1];
wire mem_clk = USE_CLK2X ? clk_2x : clk;

always @(posedge mem_clk) begin
    if (en && we) begin
        mem[addr] <= din;
    end
end

always @(posedge mem_clk or posedge rst) begin
    if (rst) begin
        dout <= '0;
    end
    else if (en && !we) begin
        dout <= mem[addr];
    end
end

endmodule
