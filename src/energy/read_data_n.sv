module read_data_n #(
    parameter DATAMEM_DATA_WIDTH = 16
) (
    input clk,
    input rst,
    input logic stall/*by accum*/,

    input logic en_decision_in,
    input logic decision_in,

    input logic read_sel_inctrl,
    input logic signed [DATAMEM_DATA_WIDTH-1:0] ddatamem_indata, // direct transfer
    input logic signed [DATAMEM_DATA_WIDTH-1:0] modelvalue_indata, // need register, pass
    output logic signed [DATAMEM_DATA_WIDTH-1:0] d_outdata // E_stage
);

logic signed [DATAMEM_DATA_WIDTH-1:0] modelvalue_reg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        modelvalue_reg <= 'h0000;
    end
    else if (stall) begin
        modelvalue_reg <= modelvalue_reg;
    end
    else begin
        modelvalue_reg <= modelvalue_indata;
    end
end

logic overide_by_decision; // R_stage
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        overide_by_decision <= 1'b0;
    end
    else if (stall) begin
        overide_by_decision <= overide_by_decision;
    end
    else begin
        overide_by_decision <= en_decision_in && !decision_in;
    end
end

logic overide_by_decision_E;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        overide_by_decision_E <= 1'b0;
    end
    else if (stall) begin
        overide_by_decision_E <= overide_by_decision_E;
    end
    else begin
        overide_by_decision_E <= overide_by_decision;
    end
end

logic signed [DATAMEM_DATA_WIDTH-1:0] mem_value;
assign mem_value = overide_by_decision_E ? 'h0 : ddatamem_indata;

// NEED_DALAY

always_comb begin
    d_outdata = read_sel_inctrl ? mem_value : modelvalue_reg;
end

endmodule
