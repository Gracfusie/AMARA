module m_idx_processor #(
    parameter IDX_W = 8
) (
    input clk,
    input rst,
    input logic stall,
    input logic en_in,
    input logic [IDX_W-1:0] batch_in,
    input logic [1:0] batch_mask_c,
    input logic [1:0] batch_offset_c,
    output logic [IDX_W-1:0] label_A,
    output logic [IDX_W-1:0] label_B
);

logic [IDX_W-1:0] label_A_wire;
logic [IDX_W-1:0] label_B_wire;

always_comb begin
    label_A_wire = batch_in;
    label_B_wire = batch_in;
    label_A_wire[0] = 1'b0;
    label_B_wire[0] = 1'b1;
    if (batch_mask_c[0]) begin
        label_A_wire[1] = batch_offset_c[0];
        label_B_wire[1] = batch_offset_c[0];
    end
    if (batch_mask_c[1]) begin
        label_A_wire[2] = batch_offset_c[1];
        label_B_wire[2] = batch_offset_c[1];
    end
end

logic [IDX_W-1:0] label_A_reg; assign label_A = label_A_reg;
logic [IDX_W-1:0] label_B_reg; assign label_B = label_B_reg;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        label_A_reg <= 'h0;
        label_B_reg <= 'h0;
    end
    else if (stall) begin
        label_A_reg <= label_A_reg;
        label_B_reg <= label_B_reg;
    end
    else if (en_in) begin
        label_A_reg <= label_A_wire;
        label_B_reg <= label_B_wire;
    end
end

endmodule
