//--------------------------- llmem_crossbar ---------------------------//
// author   : Zhan Chen
// date     : 2025-10-28
// lastEdit : 2025-11-2
// describe : New version for label memory. Labels are stored in multiple local label memories, and accessed through a crossbar. (Considering Conflicts) This crossbar is universal for both local label memory and global label memory.

module llmem_crossbar #(
    // `ifdef SYNTHESIS
    //     parameter SUB_MEM_NUM = `MEM_N,
    //     parameter CONSUMER_NUM = `UNIT_N,
    // `else
        parameter SUB_MEM_NUM = 8,
        parameter CONSUMER_NUM = 4,
    // `endif
    parameter DTT_GLMEM_ADDR_WIDTH = 12,
    parameter TOTAL_MEM_ADDR_WIDTH = 12,
    parameter SUB_MEM_SEL_WIDTH = $clog2(SUB_MEM_NUM),
    parameter SUB_MEM_ADDR_WIDTH = TOTAL_MEM_ADDR_WIDTH - SUB_MEM_SEL_WIDTH,
    parameter LABEL_WIDTH = 8,
    parameter bit BRAM_USE_CLK2X = 1'b0
`ifndef SYNTHESIS
    ,
    parameter idB = 0,
    parameter string INIT_FILE_PREFIX = "../hex/"
`endif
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
`ifdef NEW_LMEM
`define LLMEM_DTT_ISOLATION
`endif
`ifdef DTTMEM_ISOLATION
`define LLMEM_DTT_ISOLATION
`endif
`ifdef LLMEM_DTT_ISOLATION
    input logic [CONSUMER_NUM-1:0] lookup_request,
    input logic [CONSUMER_NUM-1:0][TOTAL_MEM_ADDR_WIDTH-1:0] lookup_request_addr,
`endif
    input logic [CONSUMER_NUM-1:0] write_request,
    input logic [CONSUMER_NUM-1:0][TOTAL_MEM_ADDR_WIDTH-1:0] write_request_addr,
`ifdef NEW_LMEM
    input logic [CONSUMER_NUM-1:0] write_commit_request,
`endif

    output logic [CONSUMER_NUM-1:0] read_grant,
`ifdef LLMEM_DTT_ISOLATION
    output logic [CONSUMER_NUM-1:0] lookup_grant,
`endif
    output logic [CONSUMER_NUM-1:0][LABEL_WIDTH-1:0] read_label_data,
    output logic [CONSUMER_NUM-1:0] write_grant,
    output logic [CONSUMER_NUM-1:0][DTT_GLMEM_ADDR_WIDTH:0] read_dtt_data,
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

`ifdef LLMEM_DTT_ISOLATION
logic [SUB_MEM_NUM-1:0] dec_lookup_request [0:CONSUMER_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_lookup_request [0:SUB_MEM_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_lookup_grant_raw [0:SUB_MEM_NUM-1];
logic [SUB_MEM_NUM-1:0] mux_lookup_grant [0:CONSUMER_NUM-1];
logic [CONSUMER_NUM-1:0] lookup_grant_raw;
logic [CONSUMER_NUM-1:0][SUB_MEM_ADDR_WIDTH-1:0] sub_lookup_request_addr;
logic [SUB_MEM_NUM-1:0][SUB_MEM_ADDR_WIDTH-1:0] submem_dtt_r_addr;
`endif

logic [SUB_MEM_NUM-1:0] dec_write_request [0:CONSUMER_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_write_request [0:SUB_MEM_NUM-1];
logic [CONSUMER_NUM-1:0] arbiter_write_grant_raw [0:SUB_MEM_NUM-1];
logic [SUB_MEM_NUM-1:0] mux_write_grant [0:CONSUMER_NUM-1];

logic submem_en [0:SUB_MEM_NUM-1];
logic submem_we [0:SUB_MEM_NUM-1];
`ifdef LLMEM_DTT_ISOLATION
logic submem_lookup [0:SUB_MEM_NUM-1];
`endif
`ifdef NEW_LMEM
logic submem_commit [0:SUB_MEM_NUM-1];
`endif
logic [SUB_MEM_ADDR_WIDTH-1:0] submem_w_addr [0:SUB_MEM_NUM-1];
logic [LABEL_WIDTH-1:0] submem_w_data [0:SUB_MEM_NUM-1];
logic submem_re [0:SUB_MEM_NUM-1];
logic [SUB_MEM_ADDR_WIDTH-1:0] submem_r_addr [0:SUB_MEM_NUM-1];
logic [SUB_MEM_NUM-1:0][LABEL_WIDTH-1:0] submem_r_data;

logic [SUB_MEM_NUM-1:0][DTT_GLMEM_ADDR_WIDTH:0] subdtt_r_data;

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

`ifdef LLMEM_DTT_ISOLATION
    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_lookup_request_decoder
        binary_decoder #(
            .ADDR_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_de (
            .addr(lookup_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
            .en(lookup_request[gi]),
            .y(dec_lookup_request[gi])
        );
    end

    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_lookup_arbiter
        round_robin_arbiter #(
            .NUM_REQ(CONSUMER_NUM)
        ) inst_arbiter (
            .clk(clk),
            .rst(rst),
            .request(arbiter_lookup_request[gi]),
            .grant(arbiter_lookup_grant_raw[gi])
        );
    end
`endif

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

`ifdef LLMEM_DTT_ISOLATION
    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_lookup_grant_mux
        mux #(
            .WIDTH(1),
            .SEL_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_mux (
            .data_in(mux_lookup_grant[gi]),
            .sel(lookup_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
            .data_out(lookup_grant_raw[gi])
        );
    end
`endif

    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_read_data_mux
        mux #(
            .WIDTH(LABEL_WIDTH),
            .SEL_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_mux (
            .data_in(submem_r_data),
            .sel(read_data_sel[gi]),
            // the same as binary decoder, but NOTE: if the momory read is not combinational, need to register the addr!!
            // now we use "dual_ram_model", don't need to register
            .data_out(read_label_data[gi])
            // this is the module output port
        );
    end

    // Like "gen_read_data_mux" => gen dtt result 
    for (gi = 0; gi < CONSUMER_NUM; gi++) begin : gen_dtt_data_mux
        mux #(
            .WIDTH(DTT_GLMEM_ADDR_WIDTH+1),
            .SEL_WIDTH(SUB_MEM_SEL_WIDTH)
        ) inst_mux (
            .data_in(subdtt_r_data),
`ifdef LLMEM_DTT_ISOLATION
            .sel(lookup_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
`else
            .sel(write_request_addr[gi][SUB_MEM_SEL_WIDTH-1:0]),
`endif
            .data_out(read_dtt_data[gi])
        );
    end
    //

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

`ifdef LLMEM_DTT_ISOLATION
always_comb begin
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
        for (int j = 0; j < CONSUMER_NUM; j++) begin
            arbiter_lookup_request[i][j] = dec_lookup_request[j][i];
        end
    end
end

always_comb begin
    for (int i = 0; i < CONSUMER_NUM; i++) begin
        for (int j = 0; j < SUB_MEM_NUM; j++) begin
            mux_lookup_grant[i][j] = arbiter_lookup_grant_raw[j][i];
        end
    end
end

always_comb begin
    lookup_grant = lookup_grant_raw;
end
`endif

always_comb begin
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
        submem_en[i] = 1'b0;
        submem_we[i] = 1'b0;
`ifdef LLMEM_DTT_ISOLATION
        submem_lookup[i] = 1'b0;
`endif
        submem_re[i] = 1'b0;
    end
    for (int i = 0; i < SUB_MEM_NUM; i++) begin
`ifdef LLMEM_DTT_ISOLATION
        submem_lookup[i] = |arbiter_lookup_grant_raw[i];
`endif
`ifdef NEW_LMEM
        submem_we[i] = submem_commit[i] & (|arbiter_write_grant_raw[i]);
`else
        submem_we[i] = |arbiter_write_grant_raw[i];
`endif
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
    `ifdef LLMEM_DTT_ISOLATION
        sub_lookup_request_addr[i] = lookup_request_addr[i][TOTAL_MEM_ADDR_WIDTH-1:SUB_MEM_SEL_WIDTH];
`endif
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

`ifdef NEW_LMEM
    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_submem_w_commit
        mux_onehot #(
            .WIDTH(1),
            .NUM_INPUTS(CONSUMER_NUM)
        ) inst_mux_onehot (
            .data_in(write_commit_request),
            .sel_onehot(arbiter_write_grant_raw[gi]),
            .data_out(submem_commit[gi])
        );
    end
`endif

`ifdef LLMEM_DTT_ISOLATION
    for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_submem_dtt_r_addr
        mux_onehot #(
            .WIDTH(SUB_MEM_ADDR_WIDTH),
            .NUM_INPUTS(CONSUMER_NUM)
        ) inst_mux_onehot (
            .data_in(sub_lookup_request_addr),
            .sel_onehot(arbiter_lookup_grant_raw[gi]),
            .data_out(submem_dtt_r_addr[gi])
        );
    end
`endif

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
        for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_sub_llmem_bram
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
            .load_en((mem_load[74] && mem_load[73:70] == 4'd3 && mem_load[59:54] == k)), .load_addr(mem_load[53:38]), .load_data(mem_load[37:0]));
    end
`elsif SYNTHESIS
    always_comb begin
        submem_r_data = '0; // Placeholder for synthesis
    end
`else
    generate
        for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_sub_llmem
            dual_ram_model #(
                .ADDR_WIDTH(SUB_MEM_ADDR_WIDTH),
                .T(logic [LABEL_WIDTH-1:0]),
                .INIT_FILE(
                    $sformatf("%sllmem_block%0d_submem%0d.hex", INIT_FILE_PREFIX, idB, gi)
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

//--------------------------- dtt memory ---------------------------//

`ifdef FPGA_WORKFLOW
    generate
        for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_sub_dtt_bram
            fpga_tdp_bram #(
                .ADDR_WIDTH(SUB_MEM_ADDR_WIDTH),
                .DATA_WIDTH(DTT_GLMEM_ADDR_WIDTH+1),
                .USE_CLK2X(BRAM_USE_CLK2X)
            ) inst_fpga_bram (
                .clk        (clk),
                .clk_2x     (clk_2x),
`ifdef LLMEM_DTT_ISOLATION
                .en         (submem_lookup[gi]),
`else
                .en         (submem_we[gi]),
`endif
                .we         (1'b0),
                .w_addr     ({SUB_MEM_ADDR_WIDTH{1'b0}}),
                .w_data     ({DTT_GLMEM_ADDR_WIDTH+1{1'b0}}),
`ifdef LLMEM_DTT_ISOLATION
                .re         (submem_lookup[gi]),
`else
                .re         (submem_we[gi]),
`endif
`ifdef LLMEM_DTT_ISOLATION
                .r_addr     (submem_dtt_r_addr[gi]),
`else
                .r_addr     (submem_w_addr[gi]),
`endif
                .r_data     (subdtt_r_data[gi])
            );
        end
    endgenerate
`elsif AMARA_ASIC
    for (genvar k=0; k<SUB_MEM_NUM; k++) begin : gen_asic_dtt
        amara_label_sram #(.AW(SUB_MEM_ADDR_WIDTH), .DW(DTT_GLMEM_ADDR_WIDTH+1)) mem (
            .clk(clk), .we(1'b0), .wa('0), .wd('0),
`ifdef LLMEM_DTT_ISOLATION
            .re(submem_lookup[k]), .ra(submem_dtt_r_addr[k]),
`else
            .re(submem_we[k]), .ra(submem_w_addr[k]),
`endif
            .rd(subdtt_r_data[k]), .load_en((mem_load[74] && mem_load[73:70] == 4'd4 && mem_load[59:54] == k)), .load_addr(mem_load[53:38]), .load_data(mem_load[37:0]));
    end
`elsif SYNTHESIS
    
`else
    generate
        for (gi = 0; gi < SUB_MEM_NUM; gi++) begin : gen_sub_dtt
            dual_ram_model #(
                .ADDR_WIDTH(SUB_MEM_ADDR_WIDTH),
                .T(logic [DTT_GLMEM_ADDR_WIDTH:0]),
                .INIT_FILE(
                    $sformatf("%sdttmem_block%0d_submem%0d.hex", INIT_FILE_PREFIX, idB, gi)
                )
            ) inst_ram_model (
                .clk        (clk),
`ifdef LLMEM_DTT_ISOLATION
                .en         (submem_lookup[gi]),
`else
                .en         (submem_we[gi]),
`endif
                .we         (1'b0),
                .w_addr     ({SUB_MEM_ADDR_WIDTH{1'b0}}),
                .w_data     ({DTT_GLMEM_ADDR_WIDTH+1{1'b0}}),
`ifdef LLMEM_DTT_ISOLATION
                .re         (submem_lookup[gi]),
`else
                .re         (submem_we[gi]),
`endif
`ifdef LLMEM_DTT_ISOLATION
                .r_addr     (submem_dtt_r_addr[gi]),
`else
                .r_addr     (submem_w_addr[gi]),
`endif
                .r_data     (subdtt_r_data[gi])
            );
        end
    endgenerate
`endif

`ifdef LLMEM_DTT_ISOLATION
`undef LLMEM_DTT_ISOLATION
`endif

endmodule
