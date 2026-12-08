module energy_accum_n #(
    parameter DATA_WIDTH = 16
) (
    input clk,
    input rst,
    input logic stall,

    input logic signed [DATA_WIDTH-1:0] penergy_in,
    input logic act_in,
    input logic finish_in,
    output logic signed [DATA_WIDTH-1:0] energy_out
);

logic signed [DATA_WIDTH-1:0] energy_reg;
assign energy_out = energy_reg;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        energy_reg <= 'h0;
    end
    else if (stall) begin
        energy_reg <= energy_reg;
    end
    else if (act_in) begin
        energy_reg <= energy_reg + penergy_in;
    end
    else if (finish_in) begin
        energy_reg <= 'h0;
    end
end


endmodule
