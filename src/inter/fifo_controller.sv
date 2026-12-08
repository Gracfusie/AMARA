module fifo_controller #(
    parameter FIFO_COMBINATION_SIZE = 2,
    parameter MAX_SAMPLE_INDEX = 8,
    parameter FIFO_BUF_LOG_DEPTH = 3,
    parameter GLMEM_ADDRWIDTH = 10
) (
    input clk,
    input rst,

    //--------------------------- interface with sort/sample ---------------------------//
    input logic [FIFO_COMBINATION_SIZE-1:0][0:0] enable_inctrl,
    input logic [FIFO_COMBINATION_SIZE-1:0][GLMEM_ADDRWIDTH-1:0] global_target_addr_indata,
    input logic [FIFO_COMBINATION_SIZE-1:0][MAX_SAMPLE_INDEX-1:0] sample_result_indata,

    output logic fifo_full_outfront,

    //--------------------------- interface with global mem ---------------------------//
    input logic globalmem_read_enable_inctrl,
    output logic fifo_data_valid_outctrl,
    output logic [GLMEM_ADDRWIDTH-1:0] globalmem_addr_outdata,
    output logic [MAX_SAMPLE_INDEX-1:0] globalmem_value_outdata
);

logic fifo_wr_en;
assign fifo_wr_en = enable_inctrl[0][0] || enable_inctrl[1][0];
logic fifo_rd_en;
assign fifo_rd_en = globalmem_read_enable_inctrl;
logic fifo_wr_double;
assign fifo_wr_double = enable_inctrl[0][0] && enable_inctrl[1][0];
logic [FIFO_COMBINATION_SIZE*(GLMEM_ADDRWIDTH+MAX_SAMPLE_INDEX)-1:0] fifo_buf_in;
always_comb begin
    if (enable_inctrl[0][0] && enable_inctrl[1][0]) begin
        fifo_buf_in = {
            sample_result_indata[1], 
            global_target_addr_indata[1], 
            sample_result_indata[0], 
            global_target_addr_indata[0]
        };
    end
    else if (enable_inctrl[0][0]) begin
        fifo_buf_in = {
            {GLMEM_ADDRWIDTH{1'b0}}, 
            {MAX_SAMPLE_INDEX{1'b0}}, 
            sample_result_indata[0], 
            global_target_addr_indata[0]
        };
    end
    else if (enable_inctrl[1][0]) begin
        fifo_buf_in = {
            {GLMEM_ADDRWIDTH{1'b0}},
            {MAX_SAMPLE_INDEX{1'b0}},
            sample_result_indata[1],
            global_target_addr_indata[1]
        };
    end
    else begin
        fifo_buf_in = 'h0;
    end
end

logic [GLMEM_ADDRWIDTH+MAX_SAMPLE_INDEX-1:0] fifo_buf_out;
logic fifo_buf_empty;
logic fifo_buf_full;
always_comb begin
    globalmem_value_outdata = fifo_buf_out[GLMEM_ADDRWIDTH+MAX_SAMPLE_INDEX-1:GLMEM_ADDRWIDTH];
    globalmem_addr_outdata = fifo_buf_out[GLMEM_ADDRWIDTH-1:0];
    fifo_data_valid_outctrl = !fifo_buf_empty;
    fifo_full_outfront = fifo_buf_full;
end


fifo #(
    .DATA_WIDTH(GLMEM_ADDRWIDTH+8),
    .BUF_WIDTH(FIFO_BUF_LOG_DEPTH)
) inst_fifo (
    .clk(clk),
    .rst(rst),
    
    .wr_en(fifo_wr_en),
    .rd_en(fifo_rd_en),
    .wr_double(fifo_wr_double),
    .buf_in(fifo_buf_in),
    .buf_out(fifo_buf_out),
    .buf_empty(fifo_buf_empty),
    .buf_full(fifo_buf_full)
);

endmodule
