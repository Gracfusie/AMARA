module stacked_comparator #(
    parameter D_W = 16,
    parameter IDX_W = 8
) (
    input clk,
    input rst,
    input logic stall,
    //--------------------------- data path ---------------------------//
    input logic signed [D_W-1:0] energy_A,
    input logic signed [D_W-1:0] energy_B,
    // input logic signed [D_W-1:0] energy_P,
    input logic [IDX_W-1:0] index_A,
    input logic [IDX_W-1:0] index_B,
    // input logic [IDX_W-1:0] index_P,

    output logic signed [D_W-1:0] energy_O,
    output logic [IDX_W-1:0] index_O,
    //--------------------------- ctrl ---------------------------//
    input logic en_in,
    input logic pass_in,
    input logic accum_in,
    input logic firstbatch_in,
    input logic max_in // [p] output max, [n] output min
);

logic signed [D_W-1:0] energy_reg;
logic [IDX_W-1:0] index_reg;
logic signed [D_W-1:0] energy_P;
assign energy_P = energy_reg;
logic [IDX_W-1:0] index_P;
assign index_P = index_reg;

logic A_le_B_flag;
always_comb begin
    A_le_B_flag = 1'b0;
    if (pass_in || accum_in) begin
        if (energy_A <= energy_B) begin
            A_le_B_flag = 1'b1;
        end
    end
end

logic signed [D_W-1:0] energy_AB;
logic [IDX_W-1:0] index_AB;
assign energy_AB = (A_le_B_flag ^ max_in) ? energy_A : energy_B;
assign index_AB = (A_le_B_flag ^ max_in) ? index_A : index_B;
// if max_in = 1, then choose A if A_le_B_flag = 0 (A>B)

logic AB_le_P_flag;
always_comb begin
    AB_le_P_flag = 1'b0;
    if (accum_in) begin
        if (energy_AB <= energy_P) begin
            AB_le_P_flag = 1'b1;
        end
    end
end

logic signed [D_W-1:0] energy_ABP;
logic [IDX_W-1:0] index_ABP;
always_comb begin
    energy_ABP = energy_AB;
    index_ABP = index_AB;
    if (!firstbatch_in) begin
        if (AB_le_P_flag ^ max_in) begin
            energy_ABP = energy_AB;
            index_ABP = index_AB;
        end
        else begin
            energy_ABP = energy_P;
            index_ABP = index_P;
        end
    end
end
// assign energy_ABP = (AB_le_P_flag ^ max_in) ? energy_AB : energy_P;
// assign index_ABP = (AB_le_P_flag ^ max_in) ? index_AB : index_P;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        energy_reg <= 'h0;
        index_reg <= 'h0;
    end
    else if (stall) begin
        energy_reg <= energy_reg;
        index_reg <= index_reg;
    end
    else begin
        if (en_in) begin
            if (accum_in) begin
                energy_reg <= energy_ABP;
                index_reg <= index_ABP;
            end
            else begin
                energy_reg <= energy_AB;
                index_reg <= index_AB;
            end
        end
        // else begin
        //     energy_reg <= 'h0;
        //     index_reg <= 'h0;
        // end
    end
end

assign energy_O = energy_reg;
assign index_O = index_reg;

endmodule
