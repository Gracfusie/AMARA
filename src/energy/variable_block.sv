//--------------------------- variable_block ---------------------------//
// author   : Zhan Chen
// date     : 2025-9-28
// lastEdit : 2025-11-6
// describe : i.e. "maximum variable block", multiple "variable group"s form a "variable block". For one random variable, the maximum (energy generation) parallelism is 4 * 2.
//      4 is decided by the connection/routing scheme of the hardware (refer to 'comb_mode' signal). the number of "variable group" in one "variable block" is 4. when sampling, variable groups can combine together and act as one "aggregation
//      2 is decided by the maximum number of "variable group"s in one "variable block" (refer to 'group_num' signal).

// the interface of (local_label_mem, data_mem, instr_mem) is included in variable_block and don't appear on the io interface.

module variable_block #(
    parameter U = 4, // COMBINATION_SIZE
    parameter N = 2,
    parameter DMEM_ADDR_W = 13,
    parameter DMEM_DATA_W = 16,
    parameter LLMEM_ADDR_W = 12,
    parameter LLMEM_DATA_W = 8,
    parameter LLMEM_SUB_NUM = 4,
    parameter GLMEM_ADDR_W = 12,
    parameter GLMEM_DATA_W = 8,
    parameter IROM_ADDR_W = 14,
    parameter IROM_DATA_W = 20,
    parameter bit BRAM_USE_CLK2X = 1'b0
`ifndef SYNTHESIS
    ,
    parameter string INIT_FILE_PREFIX = "../hex/",
    parameter idB = 0
`endif
    
) (
    `ifdef AMARA_ASIC
    input logic [74:0] mem_load,
    input logic [U-1:0][LLMEM_DATA_W-1:0] cfg_csr_batch_size,
    input logic [U-1:0][1:0] cfg_csr_batch_mask,
    input logic [U-1:0][1:0] cfg_csr_batch_offset,
    input logic [U-1:0][N-1:0][LLMEM_DATA_W-1:0] cfg_csr_label_id,
`endif
    input clk,
    input rst,
`ifdef FPGA_WORKFLOW
    input logic clk_2x,
`endif
    input logic [U-1:0]                     comb_flag_in,

    input logic                             pc_clear_in,
    input logic                             phase_change_flag_in,
`ifdef NEW_LMEM
    input logic [15:0]                      phase_in,
    input logic                             round_phase_in,
`endif
    // input logic [1:0]                       topsche_comb_mode_i,
    // comb flag don't influence the "enable" of variable_unit, it influences the way of index map, which is handled inside energy_unit (using batch size/mask/offset csr) TODO
    // input logic                             topsche_pc_clear_flag_i,
    // input logic [U-1:0][IROM_ADDR_W-1:0]    topsche_phase_maxpc_i,
    // input logic                             topsche_phase_change_ready_flag_i,
    // input logic [U-1:0][LLMEM_ADDR_W-1:0]   topsche_phase_lastvid_i, // for phase finish check

    // output logic [U-1:0][0:0]               partial_phase_finish_o,
    input logic  [U-1:0][0:0]               hs_ready_i,

    output logic [U*N-1:0][0:0]               hs_valid_o,
    output logic [U-1:0][0:0]               vunit_phase_end_oc,
    output logic [U-1:0][0:0]               vunit_with_vid_oc,
    output logic [U-1:0][LLMEM_ADDR_W-1:0]  vunit_local_vid_oc,
    output logic [U-1:0][LLMEM_DATA_W-1:0]  vunit_batch_oc,
    output logic [U*N-1:0][DMEM_DATA_W-1:0] vunit_buf_o,

    input logic  [U-1:0][0:0]               llmem_wrback_req_ic,
    input logic  [U-1:0][LLMEM_ADDR_W-1:0]  llmem_wrback_addr_ic,
    input logic  [U-1:0][LLMEM_DATA_W-1:0]  llmem_wrback_data_ic,
    output logic [U-1:0][0:0]               llmem_wrback_grant_oc,
    output logic [U-1:0][GLMEM_ADDR_W:0]    dttmem_data_oc,
    // write back to local label memory, data is directly from 'collector'

    output logic [U-1:0][0:0]               glmem_rd_req_omc,
    output logic [U-1:0][GLMEM_ADDR_W-1:0]  glmem_addr_req_omc,
    input logic [U-1:0][GLMEM_DATA_W-1:0]   glmem_data_res_im,
    input logic [U-1:0][0:0]                glmem_access_valid_imc
`ifdef FIRST_READ_MC
    ,input logic mc_rx_valid,
    input logic [LLMEM_ADDR_W-1:0] mc_rx_addr,
    input logic [37:0] mc_rx_data,
    output logic mc_rx_commit
`endif
`ifdef FPGA_WORKFLOW
    ,
    input logic                             fpga_llmem_rd_req_i,
    input logic                             fpga_llmem_wr_req_i,
    input logic [LLMEM_ADDR_W-1:0]          fpga_llmem_addr_i,
    input logic [LLMEM_DATA_W-1:0]          fpga_llmem_wdata_i,
    output logic                            fpga_llmem_rd_grant_o,
    output logic                            fpga_llmem_wr_grant_o,
    output logic [LLMEM_DATA_W-1:0]         fpga_llmem_rdata_o,
    output logic [GLMEM_ADDR_W:0]           fpga_dtt_rdata_o,

    input logic [U-1:0]                     fpga_dmem_rd_en_i,
    input logic [U-1:0]                     fpga_dmem_wr_en_i,
    input logic [U-1:0][DMEM_ADDR_W-1:0]    fpga_dmem_addr_i,
    input logic [U-1:0][N-1:0][DMEM_DATA_W-1:0] fpga_dmem_wdata_i,
    output logic [U-1:0][N-1:0][DMEM_DATA_W-1:0] fpga_dmem_rdata_o,
    output logic [U-1:0]                    fpga_dmem_rvalid_o,

    input logic [U-1:0]                     fpga_irom_rd_en_i,
    input logic [U-1:0]                     fpga_irom_wr_en_i,
    input logic [U-1:0][IROM_ADDR_W-1:0]    fpga_irom_addr_i,
    input logic [U-1:0][IROM_DATA_W-1:0]    fpga_irom_wdata_i,
    output logic [U-1:0][IROM_DATA_W-1:0]   fpga_irom_rdata_o,
    output logic [U-1:0]                    fpga_irom_rvalid_o
`endif
);

//--------------------------- internal signal in variable block ---------------------------//
logic [U-1:0]                           energy_instr_supply_stall;

logic [U-1:0][`INSTR_WIDTH-1:0]         sche_instruction;
// logic [U-1:0][LLMEM_ADDR_W-1:0]         sche_local_vid; // TODO
logic [U-1:0][0:0]                      sche_instr_valid;
// logic [U-1:0][0:0]                      sche_last_instr; // TODO
// logic [U-1:0][0:0]                      sche_part_en;
// logic [U-1:0][0:0]                      sche_phase_reachmax_flag;

logic [U-1:0][0:0]                      energy_req_datamem_rd;
logic [U-1:0][DMEM_ADDR_W-1:0]          energy_req_datamem_addr;
logic [U-1:0][N-1:0][DMEM_DATA_W-1:0]   energy_res_datamem_data;

logic [U-1:0][0:0]                      energy_req_llmem_rd;
logic [U-1:0][LLMEM_ADDR_W-1:0]         energy_req_llmem_addr;
`ifdef NEW_LMEM
localparam int LLMEM_ENTRY_W = 38;
`else
localparam int LLMEM_ENTRY_W = LLMEM_DATA_W;
`endif
logic [U-1:0][LLMEM_ENTRY_W-1:0]        energy_res_llmem_data;
logic [U-1:0][0:0]                      energy_res_llmem_access_valid;
`ifdef NEW_LMEM
logic [U-1:0][0:0]                      energy_req_llmem_wr;
logic [U-1:0][LLMEM_ADDR_W-1:0]         energy_req_llmem_waddr;
logic [U-1:0][LLMEM_ENTRY_W-1:0]        energy_req_llmem_wdata;
logic [U-1:0][0:0]                      energy_res_llmem_wr_grant;
`endif

`ifdef NEW_LMEM
`define LLMEM_DTT_ISOLATION
`endif
`ifdef DTTMEM_ISOLATION
`define LLMEM_DTT_ISOLATION
`endif

logic [U-1:0][N-1:0][DMEM_DATA_W-1:0]    vunit_buf_2d;
always_comb begin
    for (int i = 0; i < U; i++) begin
        for (int j = 0; j < N; j++) begin
            vunit_buf_o[i*N+j] = vunit_buf_2d[i][j];
        end
    end
end

genvar gi;
generate
    for (gi = 0; gi < U; gi++) begin : gen_variable_unit
        variable_unit #(
            .SINGLE_UNIT_NUM(N),
            .DATA_MEM_ADDR_WIDTH(DMEM_ADDR_W),
            .DATA_MEM_DATA_WIDTH(DMEM_DATA_W),
            .LABEL_MEM_ADDR_WIDTH(LLMEM_ADDR_W),
            .LABEL_MEM_DATA_WIDTH(LLMEM_DATA_W),
            .GLOBAL_LABEL_MEM_ADDR_WIDTH(GLMEM_ADDR_W),
            .GLOBAL_LABEL_MEM_DATA_WIDTH(GLMEM_DATA_W)
        ) energy_pair (
`ifdef AMARA_ASIC
    .cfg_csr_batch_size(cfg_csr_batch_size[gi]),
    .cfg_csr_batch_mask(cfg_csr_batch_mask[gi]),
    .cfg_csr_batch_offset(cfg_csr_batch_offset[gi]),
    .cfg_csr_label_id(cfg_csr_label_id[gi]),
`endif
            .clk(clk),
            .rst(rst),

            .instruction_ic(sche_instruction[gi]),
            .instr_valid_ic(sche_instr_valid[gi]),

            .datamem_rd_omc(energy_req_datamem_rd[gi]),
            .datamem_addr_omc(energy_req_datamem_addr[gi]),
            .datamem_data_im(energy_res_datamem_data[gi]),

            .llmem_rd_omc(energy_req_llmem_rd[gi]),
            .llmem_addr_omc(energy_req_llmem_addr[gi]),
            .llmem_data_im(energy_res_llmem_data[gi]),
            .llmem_access_valid_imc(energy_res_llmem_access_valid[gi]),
`ifdef NEW_LMEM
            .llmem_wr_omc(energy_req_llmem_wr[gi]),
            .llmem_wr_addr_omc(energy_req_llmem_waddr[gi]),
            .llmem_wr_data_omc(energy_req_llmem_wdata[gi]),
            .llmem_wr_grant_imc(energy_res_llmem_wr_grant[gi]),
            .phase_in(phase_in),
            .round_phase_in(round_phase_in),
`endif
            .glmem_rd_omc(glmem_rd_req_omc[gi]),
            .glmem_addr_omc(glmem_addr_req_omc[gi]),
            .glmem_data_im(glmem_data_res_im[gi]),
            .glmem_access_valid_imc(glmem_access_valid_imc[gi]),

            .instr_supply_stall_of(energy_instr_supply_stall[gi]),
            // .sampler_busy_ib(sampler_busy_ib[gi]),
            .hs_ready_ic(hs_ready_i[gi]),
            .hs_valid_oc(hs_valid_o[gi*N +: N]),
            .phase_end_oc(vunit_phase_end_oc[gi]),
            .with_vid_oc(vunit_with_vid_oc[gi]),
            .vid_oc(vunit_local_vid_oc[gi]),
            .batch_oc(vunit_batch_oc[gi]),
            .energy_buf_o(vunit_buf_2d[gi])
        );

        data_mem_ctrl #(
            .DATA_MEM_ADDR_WIDTH(DMEM_ADDR_W),
            .DATA_MEM_DATA_WIDTH(DMEM_DATA_W),
            .SINGLE_UNIT_NUM(N),
            .BRAM_USE_CLK2X(BRAM_USE_CLK2X)
`ifndef SYNTHESIS
            ,
            .idB(idB),
            .idU(gi),
            .INIT_FILE_PREFIX(INIT_FILE_PREFIX)
`endif
        ) inst_data_mem_ctrl (
`ifdef AMARA_ASIC
    .mem_load({mem_load[74] && (mem_load[63:60] == gi), mem_load[73:0]}),
`endif
            .clk(clk),
            .rst(rst),
`ifdef FPGA_WORKFLOW
            .clk_2x(clk_2x),
`endif
            .read_enable(energy_req_datamem_rd[gi]),
            .read_addr(energy_req_datamem_addr[gi]),
            .read_data(energy_res_datamem_data[gi])
`ifdef FPGA_WORKFLOW
            ,
            .ext_read_enable(fpga_dmem_rd_en_i[gi]),
            .ext_write_enable(fpga_dmem_wr_en_i[gi]),
            .ext_addr(fpga_dmem_addr_i[gi]),
            .ext_write_data(fpga_dmem_wdata_i[gi]),
            .ext_read_data(fpga_dmem_rdata_o[gi]),
            .ext_read_valid(fpga_dmem_rvalid_o[gi])
`endif
        );
    end
endgenerate

`ifdef NEW_LMEM
logic [U-1:0] new_lmem_write_request;
logic [U-1:0][LLMEM_ADDR_W-1:0] new_lmem_write_addr;
logic [U-1:0][LLMEM_ENTRY_W-1:0] new_lmem_write_data;
always_comb begin
    for (int i = 0; i < U; i++) begin
        // Cache refresh and sampled owner-label writes share each write port.
        // A sampled owner entry never needs remote-cache metadata; its global
        // writeback address remains in the separate DTT memory.
        new_lmem_write_request[i] = energy_req_llmem_wr[i] || llmem_wrback_req_ic[i];
        new_lmem_write_addr[i] = energy_req_llmem_wr[i] ? energy_req_llmem_waddr[i] : llmem_wrback_addr_ic[i];
        new_lmem_write_data[i] = energy_req_llmem_wr[i] ? energy_req_llmem_wdata[i] : {llmem_wrback_data_ic[i], 30'b0};
    end
end
`endif

`ifdef FPGA_WORKFLOW
logic [U:0] llmem_read_request_all;
logic [U:0][LLMEM_ADDR_W-1:0] llmem_read_addr_all;
`ifdef LLMEM_DTT_ISOLATION
logic [U:0] llmem_lookup_request_all;
logic [U:0][LLMEM_ADDR_W-1:0] llmem_lookup_addr_all;
`endif
logic [U:0] llmem_write_request_all;
logic [U:0][LLMEM_ADDR_W-1:0] llmem_write_addr_all;
logic [U:0] llmem_read_grant_all;
`ifdef LLMEM_DTT_ISOLATION
logic [U:0] llmem_lookup_grant_all;
`endif
logic [U:0][LLMEM_ENTRY_W-1:0] llmem_read_data_all;
logic [U:0] llmem_write_grant_all;
logic [U:0] llmem_write_commit_all;
logic [U:0][GLMEM_ADDR_W:0] llmem_dtt_data_all;
logic [U:0][LLMEM_ENTRY_W-1:0] llmem_write_data_all;

always_comb begin
    llmem_read_request_all[U-1:0] = energy_req_llmem_rd;
    llmem_read_addr_all[U-1:0] = energy_req_llmem_addr;
`ifdef NEW_LMEM
`ifdef LLMEM_DTT_ISOLATION
    llmem_lookup_request_all[U-1:0] = llmem_wrback_req_ic & llmem_write_grant_all[U-1:0] & ~energy_req_llmem_wr;
    llmem_lookup_addr_all[U-1:0] = llmem_wrback_addr_ic;
`endif
    llmem_write_request_all[U-1:0] = new_lmem_write_request;
    llmem_write_addr_all[U-1:0] = new_lmem_write_addr;
    llmem_write_data_all[U-1:0] = new_lmem_write_data;
    llmem_write_commit_all[U-1:0] = new_lmem_write_request;
`elsif LLMEM_DTT_ISOLATION
    llmem_lookup_request_all[U-1:0] = llmem_wrback_req_ic;
    llmem_lookup_addr_all[U-1:0] = llmem_wrback_addr_ic;
    llmem_write_request_all[U-1:0] = llmem_wrback_req_ic;
    llmem_write_addr_all[U-1:0] = llmem_wrback_addr_ic;
    llmem_write_data_all[U-1:0] = llmem_wrback_data_ic;
    llmem_write_commit_all[U-1:0] = llmem_wrback_req_ic;
`else
    llmem_write_request_all[U-1:0] = llmem_wrback_req_ic;
    llmem_write_addr_all[U-1:0] = llmem_wrback_addr_ic;
    llmem_write_data_all[U-1:0] = llmem_wrback_data_ic;
    llmem_write_commit_all[U-1:0] = llmem_wrback_req_ic;
`endif

    llmem_read_request_all[U] = fpga_llmem_rd_req_i;
    llmem_read_addr_all[U] = fpga_llmem_addr_i;
`ifdef LLMEM_DTT_ISOLATION
    llmem_lookup_request_all[U] = 1'b0;
    llmem_lookup_addr_all[U] = '0;
`endif
    llmem_write_request_all[U] = fpga_llmem_wr_req_i;
    llmem_write_addr_all[U] = fpga_llmem_addr_i;
    llmem_write_data_all[U] = fpga_llmem_wdata_i;
    llmem_write_commit_all[U] = fpga_llmem_wr_req_i;

    energy_res_llmem_access_valid = llmem_read_grant_all[U-1:0];
    energy_res_llmem_data = llmem_read_data_all[U-1:0];
`ifdef NEW_LMEM
    energy_res_llmem_wr_grant = llmem_write_grant_all[U-1:0] & energy_req_llmem_wr;
    llmem_wrback_grant_oc = llmem_lookup_grant_all[U-1:0] & llmem_write_grant_all[U-1:0] & ~energy_req_llmem_wr;
`elsif LLMEM_DTT_ISOLATION
    llmem_wrback_grant_oc = llmem_write_grant_all[U-1:0] & llmem_lookup_grant_all[U-1:0];
`else
    llmem_wrback_grant_oc = llmem_write_grant_all[U-1:0];
`endif
    dttmem_data_oc = llmem_dtt_data_all[U-1:0];

    fpga_llmem_rd_grant_o = llmem_read_grant_all[U];
    fpga_llmem_rdata_o = llmem_read_data_all[U];
    fpga_llmem_wr_grant_o = llmem_write_grant_all[U];
    fpga_dtt_rdata_o = llmem_dtt_data_all[U];
end
`endif

`ifndef FPGA_WORKFLOW
`ifdef NEW_LMEM
logic [U-1:0] llmem_write_request_comb;
logic [U-1:0][LLMEM_ADDR_W-1:0] llmem_write_addr_comb;
logic [U-1:0] llmem_write_commit_comb;
logic [U-1:0] llmem_write_grant_comb;
logic [U-1:0] llmem_lookup_request_comb;
logic [U-1:0][LLMEM_ADDR_W-1:0] llmem_lookup_addr_comb;
logic [U-1:0] llmem_lookup_grant_comb;
always_comb begin
    // Only look up DTT for an owner write selected by the write arbiter.
    // This keeps the two arbiters from granting different sampler lanes.
    llmem_lookup_request_comb = llmem_wrback_req_ic & llmem_write_grant_comb & ~energy_req_llmem_wr;
    llmem_lookup_addr_comb = llmem_wrback_addr_ic;
    llmem_write_request_comb = new_lmem_write_request;
    llmem_write_addr_comb = new_lmem_write_addr;
    llmem_write_commit_comb = new_lmem_write_request;
    energy_res_llmem_wr_grant = llmem_write_grant_comb & energy_req_llmem_wr;
    llmem_wrback_grant_oc = llmem_lookup_grant_comb & llmem_write_grant_comb & ~energy_req_llmem_wr;
end
`elsif LLMEM_DTT_ISOLATION
logic [U-1:0] llmem_write_grant_comb;
logic [U-1:0] llmem_lookup_grant_comb;
always_comb begin
    llmem_wrback_grant_oc = llmem_write_grant_comb & llmem_lookup_grant_comb;
end
`endif
`endif

`ifdef FIRST_READ_MC
// Extra logical requester shares the existing physical SRAM write banks.
logic [U:0] mc_reads,mc_lookups,mc_writes,mc_write_commits;
logic [U:0][LLMEM_ADDR_W-1:0] mc_read_addrs,mc_lookup_addrs,mc_write_addrs;
logic [U:0][37:0] mc_write_data,mc_read_data;
logic [U:0] mc_read_grants,mc_lookup_grants,mc_write_grants;
logic [U:0][GLMEM_ADDR_W:0] mc_dtt;
assign mc_reads={1'b0,energy_req_llmem_rd};
assign mc_read_addrs={{LLMEM_ADDR_W{1'b0}},energy_req_llmem_addr};
assign mc_lookups={1'b0,llmem_lookup_request_comb};
assign mc_lookup_addrs={{LLMEM_ADDR_W{1'b0}},llmem_lookup_addr_comb};
assign mc_writes={mc_rx_valid,llmem_write_request_comb};
assign mc_write_commits=mc_writes;
assign mc_write_addrs={mc_rx_addr,llmem_write_addr_comb};
assign mc_write_data={mc_rx_data,new_lmem_write_data};
assign energy_res_llmem_access_valid=mc_read_grants[U-1:0];
assign energy_res_llmem_data=mc_read_data[U-1:0];
assign llmem_lookup_grant_comb=mc_lookup_grants[U-1:0];
assign llmem_write_grant_comb=mc_write_grants[U-1:0];
assign dttmem_data_oc=mc_dtt[U-1:0];
assign mc_rx_commit=mc_write_grants[U] && mc_rx_valid;
llmem_crossbar #(.SUB_MEM_NUM(LLMEM_SUB_NUM),.CONSUMER_NUM(U+1),
    .DTT_GLMEM_ADDR_WIDTH(GLMEM_ADDR_W),.TOTAL_MEM_ADDR_WIDTH(LLMEM_ADDR_W),
    .LABEL_WIDTH(38)
`ifndef SYNTHESIS
    ,.idB(idB),.INIT_FILE_PREFIX(INIT_FILE_PREFIX)
`endif
    ) inst_label_mem (
`ifdef AMARA_ASIC
    .mem_load(mem_load),
`endif
    .clk(clk),.rst(rst),.read_request(mc_reads),.read_request_addr(mc_read_addrs),
    .lookup_request(mc_lookups),.lookup_request_addr(mc_lookup_addrs),
    .write_request(mc_writes),.write_request_addr(mc_write_addrs),
    .write_commit_request(mc_write_commits),.read_grant(mc_read_grants),
    .lookup_grant(mc_lookup_grants),.read_label_data(mc_read_data),
    .write_grant(mc_write_grants),.read_dtt_data(mc_dtt),.write_label_data(mc_write_data));
`else
llmem_crossbar #(
    .SUB_MEM_NUM(LLMEM_SUB_NUM),
    .DTT_GLMEM_ADDR_WIDTH(GLMEM_ADDR_W),
    .TOTAL_MEM_ADDR_WIDTH(LLMEM_ADDR_W),
`ifdef FPGA_WORKFLOW
    .CONSUMER_NUM(U+1),
`else
    .CONSUMER_NUM(U),
`endif
    .LABEL_WIDTH(LLMEM_ENTRY_W)
`ifdef FPGA_WORKFLOW
    ,
    .BRAM_USE_CLK2X(BRAM_USE_CLK2X)
`endif
`ifndef SYNTHESIS
    ,
    .idB(idB),
    .INIT_FILE_PREFIX(INIT_FILE_PREFIX)
`endif
) inst_label_mem (
`ifdef AMARA_ASIC
    .mem_load(mem_load),
`endif
    .clk                (clk),
    .rst                (rst),
`ifdef FPGA_WORKFLOW
    .clk_2x             (clk_2x),
    .read_request       (llmem_read_request_all),
    .read_request_addr  (llmem_read_addr_all),
`ifdef LLMEM_DTT_ISOLATION
    .lookup_request     (llmem_lookup_request_all),
    .lookup_request_addr(llmem_lookup_addr_all),
`endif
    .write_request      (llmem_write_request_all),
    .write_request_addr (llmem_write_addr_all),
`ifdef NEW_LMEM
    .write_commit_request(llmem_write_commit_all),
`endif
    .read_grant         (llmem_read_grant_all),
`ifdef LLMEM_DTT_ISOLATION
    .lookup_grant       (llmem_lookup_grant_all),
`endif
    .read_label_data    (llmem_read_data_all),
    .write_grant        (llmem_write_grant_all),
    .read_dtt_data      (llmem_dtt_data_all),
    .write_label_data   (llmem_write_data_all)
`else
    .read_request       (energy_req_llmem_rd),
    .read_request_addr  (energy_req_llmem_addr),
`ifdef NEW_LMEM
    .lookup_request     (llmem_lookup_request_comb),
    .lookup_request_addr(llmem_lookup_addr_comb),
    .write_request      (llmem_write_request_comb),
    .write_request_addr (llmem_write_addr_comb),
    .write_commit_request(llmem_write_commit_comb),
`elsif LLMEM_DTT_ISOLATION
    .lookup_request     (llmem_wrback_req_ic),
    .lookup_request_addr(llmem_wrback_addr_ic),
    .write_request      (llmem_wrback_req_ic),
    .write_request_addr (llmem_wrback_addr_ic),
`else
    .write_request      (llmem_wrback_req_ic),
    .write_request_addr (llmem_wrback_addr_ic),
`endif
    .read_grant         (energy_res_llmem_access_valid),
`ifdef LLMEM_DTT_ISOLATION
    .lookup_grant       (llmem_lookup_grant_comb),
`endif
    .read_label_data    (energy_res_llmem_data),
`ifdef NEW_LMEM
    .write_grant        (llmem_write_grant_comb),
`elsif LLMEM_DTT_ISOLATION
    .write_grant        (llmem_write_grant_comb),
`else
    .write_grant        (llmem_wrback_grant_oc),
`endif
    .read_dtt_data      (dttmem_data_oc),
`ifdef NEW_LMEM
    .write_label_data   (new_lmem_write_data)
`else
    .write_label_data   (llmem_wrback_data_ic)
`endif
`endif
);
`endif

`ifdef LLMEM_DTT_ISOLATION
`undef LLMEM_DTT_ISOLATION
`endif


energy_scheduler #(
    .U(U),
    .IROM_ADDR_W(IROM_ADDR_W),
    .IROM_DATA_W(IROM_DATA_W),
    .BRAM_USE_CLK2X(BRAM_USE_CLK2X)
`ifndef SYNTHESIS
    ,
    .idB(idB),
    .INIT_FILE_PREFIX(INIT_FILE_PREFIX)
`endif
) inst_energy_scheduler (
`ifdef AMARA_ASIC
    .mem_load(mem_load),
`endif
    .clk                        (clk),
    .rst                        (rst),
`ifdef FPGA_WORKFLOW
    .clk_2x                     (clk_2x),
`endif
    .comb_flag_in               (comb_flag_in),
    .pc_clear_in                (pc_clear_in),   
    .phase_change_flag_in       (phase_change_flag_in),
    .instr_supply_stall_inback  (energy_instr_supply_stall),
    // .comb_mode_in(topsche_comb_mode_i),
    // .phase_maxpc_in(topsche_phase_maxpc_i),
    // .pc_clear_flag_in(topsche_pc_clear_flag_i),
    .instruction_out            (sche_instruction),
    // .local_vid_out(sche_local_vid),
    .instr_valid_out            (sche_instr_valid)
`ifdef FPGA_WORKFLOW
    ,
    .ext_irom_read_en           (fpga_irom_rd_en_i),
    .ext_irom_write_en          (fpga_irom_wr_en_i),
    .ext_irom_addr              (fpga_irom_addr_i),
    .ext_irom_wdata             (fpga_irom_wdata_i),
    .ext_irom_rdata             (fpga_irom_rdata_o),
    .ext_irom_rvalid            (fpga_irom_rvalid_o)
`endif
    // .last_instr_out(sche_last_instr),

    // .phase_reachmax_flag_out(sche_phase_reachmax_flag)
);

// generate
//     for (gi = 0; gi < U; gi++) begin : phase_check_gen
//         phase_finish_check inst_phase (
//             .clk(clk),
//             .rst(rst),
//             .part_enable(sche_part_en[gi]),
//             .target_variable_id_inctrl(topsche_phase_lastvid_i[gi]),
//             .phase_max_reach_flag_inctrl(sche_phase_reachmax_flag[gi]),
//             .refresh_inctrl(topsche_phase_change_ready_flag_i),
//             .exe_fin_state_in(collector_enable[gi]),
//             .exe_fin_id_in(collector_local_vid[gi]),
//             .unit_phase_finish_out(partial_phase_finish_o[gi])
//         );
//     end
// endgenerate


endmodule
