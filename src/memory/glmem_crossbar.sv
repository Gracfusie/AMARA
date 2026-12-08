//--------------------------- glmem_crossbar ---------------------------//
// author   : Zhan Chen
// date     : 2025-10-28
// lastEdit : 2025-11-2
// describe : New version for label memory. Labels are stored in multiple local label memories, and accessed through a crossbar. (Considering Conflicts) This crossbar is universal for both local label memory and global label memory - but here for global label memory. (local label memory share same signal with dtt memory)

/*
//--------------------------- address allocation ---------------------------//
MSB: submemory address
sub_write_request_addr[i] = write_request_addr[i][TOTAL_MEM_ADDR_WIDTH-1:SUB_MEM_SEL_WIDTH];
sub_read_request_addr[i] = read_request_addr[i][TOTAL_MEM_ADDR_WIDTH-1:SUB_MEM_SEL_WIDTH];
LSB: submemory select
read_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]
decode as 1-hot signal: dec_read_request.
control the path of grant(valid) + data signal.
*/


module glmem_crossbar #(
    parameter SUB_MEM_NUM = 8,
    parameter TOTAL_MEM_ADDR_WIDTH = 12,
    parameter SUB_MEM_SEL_WIDTH = $clog2(SUB_MEM_NUM),
    parameter SUB_MEM_ADDR_WIDTH = TOTAL_MEM_ADDR_WIDTH - SUB_MEM_SEL_WIDTH,
    parameter CONSUMER_NUM = 4,
    parameter LABEL_WIDTH = 8,
`ifndef SYNTHESIS
    parameter string INIT_FILE_PREFIX = "../hex/",
`else
    parameter INIT_FILE_PREFIX = "../hex/",
`endif
    parameter bit BRAM_USE_CLK2X = 1'b0
) (
    `ifdef AMARA_ASIC
    input logic [74:0] mem_load,
`endif
    input clk,
    input rst,
`ifdef FPGA_WORKFLOW
    input logic clk_2x,
`endif
    
    input logic [CONSUMER_NUM-1:0] read_request,
    input logic [CONSUMER_NUM-1:0][TOTAL_MEM_ADDR_WIDTH-1:0] read_request_addr,
    input logic [CONSUMER_NUM-1:0] write_request,
    input logic [CONSUMER_NUM-1:0][TOTAL_MEM_ADDR_WIDTH-1:0] write_request_addr,

    output logic [CONSUMER_NUM-1:0] read_grant,
    output logic [CONSUMER_NUM-1:0][LABEL_WIDTH-1:0] read_label_data,
    output logic [CONSUMER_NUM-1:0] write_grant,
    // NOTE: write may not be granted
    input logic [CONSUMER_NUM-1:0][LABEL_WIDTH-1:0] write_label_data
);

logic [SUB_MEM_NUM-1:0] dec_read_request [0:CONSUMER_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_read_request [0:SUB_MEM_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_read_grant_raw [0:SUB_MEM_NUM-1];
logic [SUB_MEM_NUM-1:0] mux_read_grant [0:CONSUMER_NUM-1];
logic [CONSUMER_NUM-1:0] read_grant_raw;
logic [CONSUMER_NUM-1:0][SUB_MEM_SEL_WIDTH-1:0] read_data_sel;

`ifdef FPGA_WORKFLOW
logic [CONSUMER_NUM-1:0][SUB_MEM_SEL_WIDTH-1:0] read_data_sel_d;
`endif

logic [SUB_MEM_NUM-1:0] dec_write_request [0:CONSUMER_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_write_request [0:SUB_MEM_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_write_grant_raw [0:SUB_MEM_NUM-1];
logic [SUB_MEM_NUM-1:0] mux_write_grant [0:CONSUMER_NUM-1];

logic submem_en [0:SUB_MEM_NUM-1];
logic submem_we [0:SUB_MEM_NUM-1];
logic [SUB_MEM_ADDR_WIDTH-1:0] submem_w_addr [0:SUB_MEM_NUM-1];
logic [LABEL_WIDTH-1:0] submem_w_data [0:SUB_MEM_NUM-1];
logic submem_re [0:SUB_MEM_NUM-1];
logic [SUB_MEM_ADDR_WIDTH-1:0] submem_r_addr [0:SUB_MEM_NUM-1];
logic [SUB_MEM_NUM-1:0][LABEL_WIDTH-1:0] submem_r_data;

genvar gi;
generate
    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_read_request_decoder
        binary_decoder #(
            .ADDR_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_de (
            .addr(read_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
            // NOTE: use LSB to select sub memory.
            .en(read_request[gi]),
            .y(dec_read_request[gi])
        );
    end

    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_read_arbiter
        round_robin_arbiter #(
            .NUM_REQ(CONSUMER_NUM)
        ) inst_arbiter (
            .clk(clk),
            .rst(rst),
            .request(arbiter_read_request[gi]),
            .grant(arbiter_read_grant_raw[gi])
        );
    end

    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_read_grant_mux
        mux #(
            .WIDTH(1),
            .SEL_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_mux (
            .data_in(mux_read_grant[gi]),
            .sel(read_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
            // the same as binary decoder
            .data_out(read_grant_raw[gi])
            // this is the module output port
        );
    end

    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_read_data_mux
        mux #(
            .WIDTH(LABEL_WIDTH),
            .SEL_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_mux (
            .data_in(submem_r_data),
            .sel(read_data_sel[gi]),
            // the same as binary decoder, but NOTE: if the memory read is not combinational, need to register the addr!!
            // now we use "dual_ram_model", don't need to register
            .data_out(read_label_data[gi])
            // this is the module output port
        );
    end

    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_write_request_decoder
        binary_decoder #(
            .ADDR_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_de (
            .addr(write_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
            // NOTE: use LSB to select sub memory.
            .en(write_request[gi]),
            .y(dec_write_request[gi])
        );
    end

    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_write_arbiter
        round_robin_arbiter #(
            .NUM_REQ(CONSUMER_NUM)
        ) inst_arbiter (
            .clk(clk),
            .rst(rst),
            .request(arbiter_write_request[gi]),
            .grant(arbiter_write_grant_raw[gi])
        );
    end

    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_write_grant_mux
        mux #(
            .WIDTH(1),
            .SEL_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_mux (
            .data_in(mux_write_grant[gi]),
            .sel(write_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
            // the same as binary decoder
            .data_out(write_grant[gi])
            // this is the module output port
        );
    end
endgenerate

always_comb begin
    for (int i = 0; i < CONSUMER_NUM; i++) begin
`ifdef FPGA_WORKFLOW
        read_data_sel[i] = read_data_sel_d[i];
`else
        read_data_sel[i] = read_request_addr[i][SUB_MEM_SEL_WIDTH-1:0];
`endif
    end
end

`ifdef FPGA_WORKFLOW
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        read_grant <= '0;
        read_data_sel_d <= '0;
    end
    else begin
        read_grant <= read_grant_raw;
        for (int i = 0; i < CONSUMER_NUM; i++) begin
            if (read_grant_raw[i]) begin
                read_data_sel_d[i] <= read_request_addr[i][SUB_MEM_SEL_WIDTH-1:0];
            end
        end
    end
end
`else
always_comb begin
    read_grant = read_grant_raw;
end
`endif

// Rearrange the arbiter read request from consmuer decoded request
always_comb begin
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
        for (int j = 0; j < CONSUMER_NUM; j++) begin
            arbiter_read_request[i][j] = dec_read_request[j][i];
        end
    end
end

always_comb begin
    for (int i = 0; i < CONSUMER_NUM; i++) begin
        for (int j = 0; j < SUB_MEM_NUM; j++) begin
            mux_read_grant[i][j] = arbiter_read_grant_raw[j][i];
        end
    end
end

// Rearrange the arbiter write request from consmuer decoded request
always_comb begin
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
        for (int j = 0; j < CONSUMER_NUM; j++) begin
            arbiter_write_request[i][j] = dec_write_request[j][i];
        end
    end
end

always_comb begin
    for (int i = 0; i < CONSUMER_NUM; i++) begin
        for (int j = 0; j < SUB_MEM_NUM; j++) begin
            mux_write_grant[i][j] = arbiter_write_grant_raw[j][i];
        end
    end
end



always_comb begin
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
        submem_en[i] = 1'b0;
        submem_we[i] = 1'b0;
        submem_re[i] = 1'b0;
    end
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
        submem_we[i] = |arbiter_write_grant_raw[i];
        submem_re[i] = |arbiter_read_grant_raw[i];
        submem_en[i] = submem_we[i] | submem_re[i];
    end
end

// address, w_data for each submem is acquired from one-hot grant signal

logic [CONSUMER_NUM-1:0][SUB_MEM_ADDR_WIDTH-1:0] sub_write_request_addr;
logic [CONSUMER_NUM-1:0][SUB_MEM_ADDR_WIDTH-1:0] sub_read_request_addr;
always_comb begin
    for (int i = 0; i < CONSUMER_NUM; i++) begin
        sub_write_request_addr[i] = write_request_addr[i][TOTAL_MEM_ADDR_WIDTH-1:SUB_MEM_SEL_WIDTH];
        sub_read_request_addr[i] = read_request_addr[i][TOTAL_MEM_ADDR_WIDTH-1:SUB_MEM_SEL_WIDTH];
    end
end

generate
    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_submem_w_addr
        mux_onehot #(
            .WIDTH(SUB_MEM_ADDR_WIDTH),
            .NUM_INPUTS(CONSUMER_NUM)
        ) inst_mux_onehot (
            .data_in(sub_write_request_addr),
            .sel_onehot(arbiter_write_grant_raw[gi]),
            .data_out(submem_w_addr[gi])
        );
    end

    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_submem_w_data
        mux_onehot #(
            .WIDTH(LABEL_WIDTH),
            .NUM_INPUTS(CONSUMER_NUM)
        ) inst_mux_onehot (
            .data_in(write_label_data),
            .sel_onehot(arbiter_write_grant_raw[gi]),
            .data_out(submem_w_data[gi])
        );
    end

    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_submem_r_addr
        mux_onehot #(
            .WIDTH(SUB_MEM_ADDR_WIDTH),
            .NUM_INPUTS(CONSUMER_NUM)
        ) inst_mux_onehot (
            .data_in(sub_read_request_addr),
            .sel_onehot(arbiter_read_grant_raw[gi]),
            .data_out(submem_r_addr[gi])
        );
    end
endgenerate



//--------------------------- memory ---------------------------//

`ifdef FPGA_WORKFLOW
    generate
        for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_sub_glmem_bram
            fpga_tdp_bram #(
                .ADDR_WIDTH(SUB_MEM_ADDR_WIDTH),
                .DATA_WIDTH(LABEL_WIDTH),
                .USE_CLK2X(BRAM_USE_CLK2X)
            ) inst_fpga_bram (
                .clk        (clk),
                .clk_2x     (clk_2x),
                .en         (submem_en[gi]),
                .we         (submem_we[gi]),
                .w_addr     (submem_w_addr[gi]),
                .w_data     (submem_w_data[gi]),
                .re         (submem_re[gi]),
                .r_addr     (submem_r_addr[gi]),
                .r_data     (submem_r_data[gi])
            );
        end
    endgenerate
`elsif AMARA_ASIC
    for (genvar k=0; k<SUB_MEM_NUM; k++) begin : gen_asic_label
        amara_label_sram #(.AW(SUB_MEM_ADDR_WIDTH), .DW(LABEL_WIDTH)) mem (
            .clk(clk), .we(submem_en[k] && submem_we[k]), .wa(submem_w_addr[k]), .wd(submem_w_data[k]),
            .re(submem_en[k] && submem_re[k]), .ra(submem_r_addr[k]), .rd(submem_r_data[k]),
            .load_en((mem_load[74] && mem_load[73:70] == 4'd5 && mem_load[59:54] == k)), .load_addr(mem_load[53:38]), .load_data(mem_load[37:0]));
    end
`elsif SYNTHESIS
    always_comb begin
        submem_r_data = '0; // Placeholder for synthesis
    end
`else
    generate
        for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_sub_glmem
            dual_ram_model #(
                .ADDR_WIDTH(SUB_MEM_ADDR_WIDTH),
                .T(logic [LABEL_WIDTH-1:0]),
                .INIT_FILE(
                    $sformatf("%sglmem_submem%0d.hex", INIT_FILE_PREFIX, gi)
                )
            ) inst_ram_model (
                .clk        (clk),
                .en         (submem_en[gi]),
                .we         (submem_we[gi]),
                .w_addr     (submem_w_addr[gi]),
                .w_data     (submem_w_data[gi]),
                .re         (submem_re[gi]),
                .r_addr     (submem_r_addr[gi]),
                .r_data     (submem_r_data[gi])
            );
        end
    endgenerate
`endif

endmodule
