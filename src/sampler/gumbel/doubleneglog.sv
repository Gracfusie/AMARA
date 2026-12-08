module doubleneglog (
    // input clk,
    // input rst,
    
    // input enable_inctrl,

    input logic [7:0] uni_rd_indata,
    output logic signed [15:0] gumbel_rd_outdata
);

logic [5:0] lut_in;
assign lut_in = uni_rd_indata[7:2];
logic [1:0] linear_interp;
assign linear_interp = uni_rd_indata[1:0];

logic signed [11:0] lut_lower_result;
logic signed [11:0] lut_upper_result;

dnlog_lut inst_dnlog_lut (
    .din(lut_in),
    .dout_lower(lut_lower_result),
    .dout_upper(lut_upper_result)
);

//--------------------------- linear interpolation ---------------------------//

logic signed [11:0] addshift_input [0:3];
logic signed [12:0] addshift_inter_add [0:1];
logic signed [11:0] addshift_inter_shift [0:1];
/* verilator lint_off UNUSEDSIGNAL */
logic signed [12:0] addshift_output_add;
logic signed [11:0] addshift_output_shift;

always_comb begin
    addshift_input[0] = 12'b0;
    addshift_input[1] = 12'b0;
    addshift_input[2] = 12'b0;
    addshift_input[3] = 12'b0;
    if (linear_interp == 2'b00) begin
        addshift_input[0] = lut_lower_result;
        addshift_input[1] = lut_lower_result;
        addshift_input[2] = lut_lower_result;
        addshift_input[3] = lut_lower_result;
    end
    else if (linear_interp == 2'b01) begin
        addshift_input[0] = lut_lower_result;
        addshift_input[1] = lut_lower_result;
        addshift_input[2] = lut_lower_result;
        addshift_input[3] = lut_upper_result;
    end
    else if (linear_interp == 2'b10) begin
        addshift_input[0] = lut_lower_result;
        addshift_input[1] = lut_lower_result;
        addshift_input[2] = lut_upper_result;
        addshift_input[3] = lut_upper_result;
    end
    else if (linear_interp == 2'b11) begin
        addshift_input[0] = lut_lower_result;
        addshift_input[1] = lut_upper_result;
        addshift_input[2] = lut_upper_result;
        addshift_input[3] = lut_upper_result;
    end

    // add result should be implicitly extended to 13 bits?
    addshift_inter_add[0] = addshift_input[0] + addshift_input[1];
    addshift_inter_add[1] = addshift_input[2] + addshift_input[3];
    // addshift_inter_shift[0] = (addshift_inter_add[0] >>> 1)[11:0];
    // addshift_inter_shift[1] = {addshift_inter_add[1] >>> 1}[11:0];
    addshift_inter_shift[0] = addshift_inter_add[0][12:1];
    addshift_inter_shift[1] = addshift_inter_add[1][12:1];

    addshift_output_add = addshift_inter_shift[0] + addshift_inter_shift[1];
    // addshift_output_shift = {addshift_output_add >>> 1}[11:0];
    addshift_output_shift = addshift_output_add[12:1];

end

// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         gumbel_rd_outdata <= 16'b0;
//     end
//     else if (enable_inctrl) begin   
always_comb begin
        gumbel_rd_outdata = {{4{addshift_output_shift[11]}}, addshift_output_shift};
        // sign bit extension
end
//     end
// end

endmodule
