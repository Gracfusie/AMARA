module energy_buffer_n #(
    parameter DATA_WIDTH = 16
) (
    input clk,
    input rst,
    input logic stall,

    input logic unsigned [DATA_WIDTH-1:0] energy_in,

    input logic finish_in,
    output logic unsigned [DATA_WIDTH-1:0] energy_buffer_out
);

logic unsigned [DATA_WIDTH-1:0] energy_buffer;
assign energy_buffer_out = energy_buffer;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        energy_buffer <= 'h0;
    end
    else if (stall) begin
        energy_buffer <= energy_buffer;
    end
    else if (finish_in) begin
        energy_buffer <= energy_in;
    end
end

endmodule
