module process_op_n #(
    parameter MAX_LABEL_INDEX = 8,
    parameter ENERGY_DATA_WIDTH = 16
    // parameter DATAMEM_ADDR_WIDTH = 10
) (
    input clk,
    input rst,
    input stall,

    input logic is_model_in,
    input logic [1:0] model_type_in,
    input logic is_decision_in,
    input logic is_ftmp_and_label_in,
    input logic is_ftmp_and_nlabel_in,
    input logic is_ftmp_and_curr_label_in,
    input logic is_ftmp_and_ncurr_label_in,
    input logic is_ftmp_relay_in,
    
    input logic unsigned [MAX_LABEL_INDEX-1:0] fetched_in,
    input logic unsigned [MAX_LABEL_INDEX-1:0] current_label_in,
    //--------------------------- data output ---------------------------//
    output logic decision_out,
    output logic signed [ENERGY_DATA_WIDTH-1:0] penergy_out
    // output logic unsigned [DATAMEM_ADDR_WIDTH-1:0] offset_addr_outdata
    // OFFSET related logic is transferred to process_op_ctrl unit because it's same for all units.
);

logic signed [ENERGY_DATA_WIDTH-1:0] penergy_reg;
logic decision_reg;
localparam int FTMP_FRAC_BITS = 8;
localparam logic signed [ENERGY_DATA_WIDTH-1:0] FTMP_ONE =
    ({{(ENERGY_DATA_WIDTH-1){1'b0}}, 1'b1} << FTMP_FRAC_BITS);
logic signed [ENERGY_DATA_WIDTH-1:0] factor_tmp_reg;
// logic unsigned [DATAMEM_ADDR_WIDTH-1:0] offset_reg;

logic unsigned [MAX_LABEL_INDEX-1:0] smoothu_n_label_data;
logic unsigned [MAX_LABEL_INDEX-1:0] smoothu_c_label_data;
logic [1:0] smoothu_model_type;
logic signed [ENERGY_DATA_WIDTH-1:0] smoothu_cost;
logic decision;

//--------------------------- smooth unit ---------------------------//
always_comb begin
    smoothu_n_label_data = fetched_in;
    smoothu_c_label_data = current_label_in;
    smoothu_model_type = model_type_in;
end
smooth_unit smooth_unit_inst (
    .en(is_model_in),
    .en_decision(is_decision_in),
    .n_label_data(smoothu_n_label_data),
    .c_label_data(smoothu_c_label_data),
    .model_type(smoothu_model_type),
    .decision_out(decision),
    .cost_out(smoothu_cost)
);

//--------------------------- penergy_reg ---------------------------//

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        penergy_reg <= 'h0000;
    end 
    else if (stall) begin
        penergy_reg <= penergy_reg;
    end
    else begin
        // if (data_op_inctrl) begin
        //     penergy_reg <= fetched_in;
        // end 
        // if (register_op_inctrl) begin end
        if (is_ftmp_relay_in) begin
            penergy_reg <= factor_tmp_reg;
        end
        else if (is_model_in) begin
            penergy_reg <= smoothu_cost;
        end
        else begin
            penergy_reg <= 'h0000;
        end
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        decision_reg <= 1'b0;
    end 
    else if (stall) begin
        decision_reg <= decision_reg;
    end
    else begin
        if (is_decision_in) begin
            decision_reg <= decision;
        end 
        else begin
            decision_reg <= 1'b0;
        end
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        factor_tmp_reg <= FTMP_ONE;
    end
    else if (stall) begin
        factor_tmp_reg <= factor_tmp_reg;
    end
    else begin
        if (is_ftmp_relay_in) begin
            factor_tmp_reg <= FTMP_ONE;
        end
        else if (is_ftmp_and_label_in) begin
            factor_tmp_reg <= fetched_in[0] ? factor_tmp_reg : 'h0000;
        end
        else if (is_ftmp_and_nlabel_in) begin
            factor_tmp_reg <= fetched_in[0] ? 'h0000 : factor_tmp_reg;
        end
        else if (is_ftmp_and_curr_label_in) begin
            factor_tmp_reg <= current_label_in[0] ? factor_tmp_reg : 'h0000;
        end
        else if (is_ftmp_and_ncurr_label_in) begin
            factor_tmp_reg <= current_label_in[0] ? 'h0000 : factor_tmp_reg;
        end
    end
end
        

assign penergy_out = penergy_reg;
assign decision_out = decision_reg;
// assign offset_addr_outdata = offset_reg;


endmodule
