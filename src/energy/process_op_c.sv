module process_op_c #(
    // parameter LOCAL_VID_WIDTH = 10,
    parameter DATA_MEM_ADDR_WIDTH = 13,
    parameter LABEL_WIDTH = 8,
    parameter N_NUM = 2
) (
    input clk,
    input rst,
    input logic stall,
    input logic [LABEL_WIDTH-1:0] batch_size_config,
    input logic [1:0] batch_mask_config,
    input logic [1:0] batch_offset_config,

    input logic unsigned [LABEL_WIDTH-1:0] fetched_in,
    // output logic unsigned [LABEL_WIDTH-1:0] fetched_label_out, ('m' signal)

    input logic is_read_in,
    input logic [DATA_MEM_ADDR_WIDTH-1:0] read_base_address_in,
    // input logic is_model_in,

    input logic is_regoffset_in,
    input logic [3:0] ropr_in,
    input logic load_label_in,
    input logic use_label_reg_in,

    input logic batch_up_in,
    input logic var_clear_in,


//--------------------------- signal_outpipe ---------------------------//

    // output logic read_op_outpipe,
    output logic unsigned [DATA_MEM_ADDR_WIDTH-1:0] offset_address_out,

    output logic [N_NUM-1:0][LABEL_WIDTH-1:0] current_label_out
);

logic unsigned [LABEL_WIDTH-1:0] current_label_counter;
logic unsigned [LABEL_WIDTH-1:0] label_register;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        current_label_counter <= 'h0;
    end
    else if (stall) begin
        current_label_counter <= current_label_counter;
    end
    else if (batch_up_in) begin
        current_label_counter <= current_label_counter + batch_size_config;
    end
    else if (var_clear_in) begin
        current_label_counter <= 'h0;
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        label_register <= 'h0;
    end
    else if (stall) begin
        label_register <= label_register;
    end
    else if (load_label_in) begin
        label_register <= fetched_in;
    end
end

always_comb begin
    current_label_out = 'h0;
    if (use_label_reg_in) begin
        // Use fetched label register as-is; do not apply lane/batch offset rewriting.
        current_label_out[0] = label_register;
        current_label_out[1] = label_register;
    end
    else begin
        current_label_out[0] = current_label_counter;
        current_label_out[1] = current_label_counter;
        current_label_out[0][0] = 1'b0;
        current_label_out[1][0] = 1'b1;
        if (batch_mask_config[0]) begin
            current_label_out[0][1] = batch_offset_config[0];
            current_label_out[1][1] = batch_offset_config[0];
        end
        if (batch_mask_config[1]) begin
            current_label_out[0][2] = batch_offset_config[1];
            current_label_out[1][2] = batch_offset_config[1];
        end
    end
end

//--------------------------- offset_related logic ---------------------------//

logic unsigned [DATA_MEM_ADDR_WIDTH-1:0] offset_reg;
logic unsigned [DATA_MEM_ADDR_WIDTH-1:0] offset_address_reg;
// logic offset_clear_flag_reg; // NOTE: this register is to avoid "offset register" being updated based on complete address (instead of incomplete offset). (or, it prevents the setting of "real data adress register" with poor utilization)

// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         offset_clear_flag_reg <= 1'b0;
//     end 
//     else if (stall) begin
//         offset_clear_flag_reg <= offset_clear_flag_reg;
//     end
//     else begin
//         if (is_read_in) begin
//             offset_clear_flag_reg <= 1'b1;
//         end
//         else if (is_regoffset_in) begin
//             offset_clear_flag_reg <= 1'b0;
//         end
//     end
// end

logic unsigned [DATA_MEM_ADDR_WIDTH-1:0] offset_update_wire;
logic unsigned [DATA_MEM_ADDR_WIDTH-1:0] offset_addr_wire;


always_comb begin // offset update (*+) calculation
    offset_update_wire = offset_reg;
    // if (offset_clear_flag_reg) begin
    //     offset_update_wire = 'h0;
    // end
    if (is_regoffset_in) begin
        // offset_update_wire = offset_update_wire * ropr_in + { {DATA_MEM_ADDR_WIDTH-LABEL_WIDTH{1'b0}} ,fetched_in}; // TODO: detailed arithmatic implementation
        offset_update_wire = offset_reg * ropr_in + { {DATA_MEM_ADDR_WIDTH-LABEL_WIDTH{1'b0}} ,fetched_in};
    end
end

always_comb begin // address calculation
    offset_addr_wire = offset_reg;
    if (is_read_in) begin
        offset_addr_wire = offset_reg + read_base_address_in; // TODO: detailed arithmatic implementation
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        offset_reg <= 'h0000;
    end 
    else if (stall) begin
        offset_reg <= offset_reg;
    end
    else begin
        if (is_regoffset_in) begin
            offset_reg <= offset_update_wire;
        end
        else if (is_read_in) begin
            offset_reg <= 'h0000;
        end
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        offset_address_reg <= 'h0000;
    end 
    else if (stall) begin
        offset_address_reg <= offset_address_reg;
    end
    else begin
        if (is_read_in) begin
            offset_address_reg <= offset_addr_wire;
        end
        else if (is_regoffset_in) begin
            offset_address_reg <= 'h0000;
        end
    end
end

// logic read_op_reg;
// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         read_op_reg <= 1'b0;
//     end 
//     else if (stall) begin
//         read_op_reg <= read_op_reg;
//     end
//     else begin
//         read_op_reg <= is_read_in;
//     end
// end

// assign read_op_outpipe = read_op_reg;
assign offset_address_out = offset_address_reg;

endmodule
