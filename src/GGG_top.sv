//--------------------------- GGG_top ---------------------------//
// author   : Zhan Chen
// date     : 2025-9-29
// lastEdit : 2025-11-6
// describe : Full design topmodule with specific deisgn parameters.

module GGG_top #(
`ifndef SYNTHESIS
    parameter string INIT_FILE_PREFIX = "../hex/",
`endif
    parameter B = 2,
    parameter U = 4, // U cannot be easily changed.
    parameter N = 2,
    // parameter EVEC_W = U * N,
    parameter DMEM_ADDR_W = 13,
    parameter DMEM_DATA_W = 16,
    parameter LLMEM_ADDR_W = 12,
    parameter LLMEM_DATA_W = 8,
    parameter LLMEM_SUB_NUM = 4,
    parameter GLMEM_ADDR_W = 12,
    parameter GLMEM_DATA_W = 8,
    parameter GLMEM_SUB_NUM = B*2,
    parameter IROM_ADDR_W = 14,
    parameter IROM_DATA_W = 20
`ifdef FPGA_WORKFLOW
    ,parameter bit BRAM_USE_CLK2X = 1'b0
`endif
) (
    `ifdef AMARA_ASIC
    input logic [74:0] mem_load,
    input logic [B-1:0][U-1:0][LLMEM_DATA_W-1:0] cfg_csr_batch_size,
    input logic [B-1:0][U-1:0][1:0] cfg_csr_batch_mask,
    input logic [B-1:0][U-1:0][1:0] cfg_csr_batch_offset,
    input logic [B-1:0][U-1:0][N-1:0][LLMEM_DATA_W-1:0] cfg_csr_label_id,
    input logic [B-1:0][5:0] cfg_t_coeff_config,
    input logic [B-1:0] cfg_max_config,
    input logic [B-1:0][1:0] cfg_batch_offset_config,
    input logic [B-1:0][1:0] cfg_batch_mask_config,
    input logic [B-1:0][U-1:0] cfg_comb,
    input logic [15:0] cfg_phases,
    input logic [B-1:0][2*U-1:0][7:0] uniform_samples,
    output logic sweep_done,
`endif
    input clk,
    input rst
`ifdef FPGA_WORKFLOW
    ,
    input logic clk_2x,

    input logic fpga_glmem_rd_req_i,
    input logic fpga_glmem_wr_req_i,
    input logic [GLMEM_ADDR_W-1:0] fpga_glmem_addr_i,
    input logic [GLMEM_DATA_W-1:0] fpga_glmem_wdata_i,
    output logic fpga_glmem_rd_grant_o,
    output logic fpga_glmem_wr_grant_o,
    output logic [GLMEM_DATA_W-1:0] fpga_glmem_rdata_o,

    input logic [B-1:0] fpga_llmem_rd_req_i,
    input logic [B-1:0] fpga_llmem_wr_req_i,
    input logic [B-1:0][LLMEM_ADDR_W-1:0] fpga_llmem_addr_i,
    input logic [B-1:0][LLMEM_DATA_W-1:0] fpga_llmem_wdata_i,
    output logic [B-1:0] fpga_llmem_rd_grant_o,
    output logic [B-1:0] fpga_llmem_wr_grant_o,
    output logic [B-1:0][LLMEM_DATA_W-1:0] fpga_llmem_rdata_o,
    output logic [B-1:0][GLMEM_ADDR_W:0] fpga_dtt_rdata_o,

    input logic [B-1:0][U-1:0] fpga_dmem_rd_en_i,
    input logic [B-1:0][U-1:0] fpga_dmem_wr_en_i,
    input logic [B-1:0][U-1:0][DMEM_ADDR_W-1:0] fpga_dmem_addr_i,
    input logic [B-1:0][U-1:0][N-1:0][DMEM_DATA_W-1:0] fpga_dmem_wdata_i,
    output logic [B-1:0][U-1:0][N-1:0][DMEM_DATA_W-1:0] fpga_dmem_rdata_o,
    output logic [B-1:0][U-1:0] fpga_dmem_rvalid_o,

    input logic [B-1:0][U-1:0] fpga_irom_rd_en_i,
    input logic [B-1:0][U-1:0] fpga_irom_wr_en_i,
    input logic [B-1:0][U-1:0][IROM_ADDR_W-1:0] fpga_irom_addr_i,
    input logic [B-1:0][U-1:0][IROM_DATA_W-1:0] fpga_irom_wdata_i,
    output logic [B-1:0][U-1:0][IROM_DATA_W-1:0] fpga_irom_rdata_o,
    output logic [B-1:0][U-1:0] fpga_irom_rvalid_o
`endif
);


logic topsche_phase_change_ready;
logic topsche_phase_full_finish;
`ifdef AMARA_ASIC
assign sweep_done=topsche_phase_full_finish;
`endif

`ifdef NEW_LMEM
logic [15:0] topsche_phase;
logic topsche_round_phase;
`endif
// logic [B-1:0][U-1:0][LLMEM_ADDR_W-1:0]  topsche_distribute_lastvid;
// logic [B-1:0][U-1:0][IROM_ADDR_W-1:0]   topsche_distribute_maxpc;
logic [B-1:0][U-1:0]                    topsche_comb_flag;

logic [B-1:0] sort_block_phase_finish;
`ifdef FIRST_READ_MC
logic mc_idle;
logic [B-1:0] mc_rx_valid,mc_rx_commit;
logic [B-1:0][LLMEM_ADDR_W-1:0] mc_rx_addr;
logic [B-1:0][37:0] mc_rx_data;
logic [B*U-1:0] mc_gl_req,mc_gl_grant;
logic [B*U-1:0][GLMEM_ADDR_W-1:0] mc_gl_addr;
logic [B*U-1:0][7:0] mc_gl_data;
`endif

top_scheduler #(
    .B(B),
    .U(U)
    // .VID_W(LLMEM_ADDR_W),
    // .PC_W(IROM_ADDR_W)
) inst_top_scheduler (
`ifdef AMARA_ASIC
    .cfg_comb(cfg_comb), .cfg_phases(cfg_phases),
`endif
    .clk                        (clk),
    .rst                        (rst),
    .sub_phase_finish_i         (
`ifdef FIRST_READ_MC
        sort_block_phase_finish & {B{mc_idle}}
`else
        sort_block_phase_finish
`endif
    ),
    .phase_change_ready_flag_o  (topsche_phase_change_ready),
    .phase_fullcycle_flag_o     (topsche_phase_full_finish),
`ifdef NEW_LMEM
    .phase_o                    (topsche_phase),
    .round_phase_o              (topsche_round_phase),
`endif

    // .phase_maxpc_o              (topsche_distribute_maxpc),
    // .phase_lastvid_o            (topsche_distribute_lastvid),
    .comb_flag_o                (topsche_comb_flag)
);

logic [B-1:0][U-1:0] vunit_read_glmem_request;
logic [B-1:0][U-1:0][GLMEM_ADDR_W-1:0] vunit_read_glmem_addr;
logic [B-1:0][U-1:0][GLMEM_DATA_W-1:0] glmem_readfor_vunit_data;
logic [B-1:0][U-1:0] glmem_grant_vunit_read;
// logic [B-1:0][U/U_FIFO-1:0] fifo_write_glmem_request;
// logic [B-1:0][U/U_FIFO-1:0][GLMEM_ADDR_W-1:0] fifo_write_glmem_addr;
// logic [B-1:0][U/U_FIFO-1:0][GLMEM_DATA_W-1:0] fifo_write_glmem_data;
// logic [B-1:0][U/U_FIFO-1:0] glmem_grant_fifo_write;
`ifdef FPGA_WORKFLOW
localparam int GLMEM_CONSUMER_NUM = B*U + 1;
`else
localparam int GLMEM_CONSUMER_NUM = B*U;
`endif

logic [GLMEM_CONSUMER_NUM-1:0]                     sort_req_g_flat;
logic [GLMEM_CONSUMER_NUM-1:0][GLMEM_ADDR_W-1:0]   sort_addr_g_flat;
logic [GLMEM_CONSUMER_NUM-1:0][GLMEM_DATA_W-1:0]   sort_data_g_flat;
logic [GLMEM_CONSUMER_NUM-1:0]                     sort_grant_g_flat;

`ifdef FPGA_WORKFLOW
assign fpga_glmem_wr_grant_o = sort_grant_g_flat[B*U];

always_comb begin
    sort_req_g_flat[B*U] = fpga_glmem_wr_req_i;
    sort_addr_g_flat[B*U] = fpga_glmem_addr_i;
    sort_data_g_flat[B*U] = fpga_glmem_wdata_i;
end
`endif

`ifndef FIRST_READ_MC
glmem_crossbar #(
    .SUB_MEM_NUM(GLMEM_SUB_NUM),
    .TOTAL_MEM_ADDR_WIDTH(GLMEM_ADDR_W),
    .CONSUMER_NUM(GLMEM_CONSUMER_NUM),
    .LABEL_WIDTH(GLMEM_DATA_W)
`ifndef SYNTHESIS
    ,.INIT_FILE_PREFIX(INIT_FILE_PREFIX)
`endif
`ifdef FPGA_WORKFLOW
    ,.BRAM_USE_CLK2X(BRAM_USE_CLK2X)
`endif
) inst_glmem (
`ifdef AMARA_ASIC
    .mem_load(mem_load),
`endif
    .clk                    (clk),
    .rst                    (rst),
`ifdef FPGA_WORKFLOW
    .clk_2x                 (clk_2x),
`endif
`ifdef FPGA_WORKFLOW
    .read_request           ({fpga_glmem_rd_req_i, vunit_read_glmem_request}),
    .read_request_addr      ({fpga_glmem_addr_i, vunit_read_glmem_addr}),
`else
    .read_request           (vunit_read_glmem_request),
    .read_request_addr      (vunit_read_glmem_addr),
`endif
    .write_request          (sort_req_g_flat),
    .write_request_addr     (sort_addr_g_flat),    
`ifdef FPGA_WORKFLOW
    .read_grant             ({fpga_glmem_rd_grant_o, glmem_grant_vunit_read}),
    .read_label_data        ({fpga_glmem_rdata_o, glmem_readfor_vunit_data}),
`else
    .read_grant             (glmem_grant_vunit_read),
    .read_label_data        (glmem_readfor_vunit_data),
`endif
    .write_grant            (sort_grant_g_flat),
    .write_label_data       (sort_data_g_flat)
);
`else
// GL-less owner publisher: no GL SRAM instance, no GL reads.
assign mc_gl_grant='0;
assign mc_gl_data='0;
`endif


`ifdef FIRST_READ_MC
`ifndef NEW_LMEM
    initial $fatal(1,"FIRST_READ_MC requires NEW_LMEM");
`endif
`ifdef FPGA_WORKFLOW
    initial $fatal(1,"multicast FPGA timing has not been validated");
`endif
first_read_multicast #(.B(B),.U(U),.AW(GLMEM_ADDR_W),.LAW(LLMEM_ADDR_W),.BANKS(GLMEM_SUB_NUM),
    .SLOTS(`MC_SLOTS),.RXDEPTH(`MC_RXDEPTH)
`ifndef SYNTHESIS
    ,.INIT_FILE_PREFIX(INIT_FILE_PREFIX)
`endif
    ) inst_mc (
`ifdef AMARA_ASIC
    .mem_load(mem_load),
`endif
    .clk(clk),.rst(rst),.phase(topsche_phase),
    .miss_req(vunit_read_glmem_request),.miss_addr(vunit_read_glmem_addr),
    .miss_done(glmem_grant_vunit_read),.gl_req(mc_gl_req),.gl_addr(mc_gl_addr),
    .gl_grant(mc_gl_grant),.gl_data(mc_gl_data),
    .owner_commit(sort_req_g_flat & sort_grant_g_flat),.owner_addr(sort_addr_g_flat),
    .owner_req(sort_req_g_flat),.owner_data(sort_data_g_flat),.owner_ready(sort_grant_g_flat),
    .rx_valid(mc_rx_valid),.rx_addr(mc_rx_addr),.rx_data(mc_rx_data),
    .rx_commit(mc_rx_commit),.idle(mc_idle));
assign glmem_readfor_vunit_data='0; // A completion hint; EU re-reads local SRAM.
`endif

generate
genvar gi;
    for (gi = 0; gi < B; gi = gi + 1) begin : gen_block

        logic [U*N-1:0][0:0]                vunit_valid;
        logic [U-1:0][0:0]                  vunit_phase_end;
        logic [U-1:0][0:0]                  vunit_with_vid;
        logic [U-1:0][LLMEM_ADDR_W-1:0]     vunit_local_vid;
        logic [U-1:0][LLMEM_DATA_W-1:0]     vunit_batch;
        logic [U*N-1:0][DMEM_DATA_W-1:0]    vunit_buf;
        logic [U-1:0][0:0]                  grg_valid;
        logic [U*N-1:0][DMEM_DATA_W-1:0]    grg_noise_value;
        logic [U-1:0][0:0]                  sampler_ready;
        logic [U-1:0][0:0]                  sampler_valid;
        logic [U-1:0][LLMEM_DATA_W-1:0]     sampler_index;
        logic [U-1:0][LLMEM_ADDR_W-1:0]     sampler_vid;
        logic [U-1:0][0:0]                  sampler_phase_end;
        
        logic [U-1:0][0:0]                  sort_ready;
        logic [U-1:0]                       sort_req_l;
        logic [U-1:0][LLMEM_ADDR_W-1:0]     sort_addr_l;
        logic [U-1:0][LLMEM_DATA_W-1:0]     sort_data_l;
        logic [U-1:0]                       sort_grant_l;
        logic [U-1:0][GLMEM_ADDR_W:0]       sort_dttdata;
        logic [U-1:0]                       sort_req_g;
        logic [U-1:0][GLMEM_ADDR_W-1:0]     sort_addr_g;
        logic [U-1:0][GLMEM_DATA_W-1:0]     sort_data_g;
        logic [U-1:0]                       sort_grant_g;

        always_comb begin
            sort_req_g_flat[gi*U +: U] = sort_req_g;
            sort_addr_g_flat[gi*U +: U] = sort_addr_g;
            sort_data_g_flat[gi*U +: U] = sort_data_g;
            sort_grant_g = sort_grant_g_flat[gi*U +: U];
        end

        variable_block #(
            .U(U),
            .N(N),
            .DMEM_ADDR_W(DMEM_ADDR_W),
            .DMEM_DATA_W(DMEM_DATA_W),
            .LLMEM_ADDR_W(LLMEM_ADDR_W),
            .LLMEM_DATA_W(LLMEM_DATA_W),
            .LLMEM_SUB_NUM(LLMEM_SUB_NUM),
            .GLMEM_ADDR_W(GLMEM_ADDR_W),
            .GLMEM_DATA_W(GLMEM_DATA_W),
            .IROM_ADDR_W(IROM_ADDR_W),
            .IROM_DATA_W(IROM_DATA_W)
        `ifdef FPGA_WORKFLOW
            ,.BRAM_USE_CLK2X(BRAM_USE_CLK2X)
        `else
        `ifndef SYNTHESIS
            ,.INIT_FILE_PREFIX(INIT_FILE_PREFIX),
            .idB(gi)
        `endif
        `endif
        ) inst_cu (
`ifdef AMARA_ASIC
    .cfg_csr_batch_size(cfg_csr_batch_size[gi]),
    .cfg_csr_batch_mask(cfg_csr_batch_mask[gi]),
    .cfg_csr_batch_offset(cfg_csr_batch_offset[gi]),
    .cfg_csr_label_id(cfg_csr_label_id[gi]),
`endif
`ifdef AMARA_ASIC
    .mem_load({mem_load[74] && (mem_load[69:64] == gi), mem_load[73:0]}),
`endif
            .clk(clk),
            .rst(rst),
`ifdef FPGA_WORKFLOW
            .clk_2x(clk_2x),
`endif
            .comb_flag_in                       (topsche_comb_flag[gi]),
            .pc_clear_in                        (topsche_phase_full_finish),
            .phase_change_flag_in               (topsche_phase_change_ready),
`ifdef NEW_LMEM
            .phase_in                           (topsche_phase),
            .round_phase_in                     (topsche_round_phase),
`endif
            // .topsche_pc_clear_flag_i            (topsche_phase_full_finish),
            // .topsche_phase_maxpc_i              (topsche_distribute_maxpc[gi]),
            // .topsche_phase_change_ready_flag_i  (topsche_phase_change_ready),
            // .topsche_phase_lastvid_i            (topsche_distribute_lastvid[gi]),
            // .partial_phase_finish_o             (distribute_phase_finish[gi]),
            
            .hs_ready_i                         (sampler_ready),
            .hs_valid_o                         (vunit_valid),
            .vunit_phase_end_oc                 (vunit_phase_end),
            .vunit_with_vid_oc                  (vunit_with_vid),
            .vunit_local_vid_oc                 (vunit_local_vid),
            .vunit_batch_oc                     (vunit_batch),
            .vunit_buf_o                        (vunit_buf),

            .llmem_wrback_req_ic                (sort_req_l),
            .llmem_wrback_addr_ic               (sort_addr_l),
            .llmem_wrback_data_ic               (sort_data_l),
            .llmem_wrback_grant_oc              (sort_grant_l),
            .dttmem_data_oc                     (sort_dttdata),
            
            .glmem_rd_req_omc                   (vunit_read_glmem_request[gi]),
            .glmem_addr_req_omc                 (vunit_read_glmem_addr[gi]),
            .glmem_data_res_im                  (glmem_readfor_vunit_data[gi]),
            .glmem_access_valid_imc             (glmem_grant_vunit_read[gi])
`ifdef FIRST_READ_MC
            ,.mc_rx_valid(mc_rx_valid[gi]),.mc_rx_addr(mc_rx_addr[gi]),
            .mc_rx_data(mc_rx_data[gi]),.mc_rx_commit(mc_rx_commit[gi])
`endif
`ifdef FPGA_WORKFLOW
            ,
            .fpga_llmem_rd_req_i                (fpga_llmem_rd_req_i[gi]),
            .fpga_llmem_wr_req_i                (fpga_llmem_wr_req_i[gi]),
            .fpga_llmem_addr_i                  (fpga_llmem_addr_i[gi]),
            .fpga_llmem_wdata_i                 (fpga_llmem_wdata_i[gi]),
            .fpga_llmem_rd_grant_o              (fpga_llmem_rd_grant_o[gi]),
            .fpga_llmem_wr_grant_o              (fpga_llmem_wr_grant_o[gi]),
            .fpga_llmem_rdata_o                 (fpga_llmem_rdata_o[gi]),
            .fpga_dtt_rdata_o                   (fpga_dtt_rdata_o[gi]),

            .fpga_dmem_rd_en_i                  (fpga_dmem_rd_en_i[gi]),
            .fpga_dmem_wr_en_i                  (fpga_dmem_wr_en_i[gi]),
            .fpga_dmem_addr_i                   (fpga_dmem_addr_i[gi]),
            .fpga_dmem_wdata_i                  (fpga_dmem_wdata_i[gi]),
            .fpga_dmem_rdata_o                  (fpga_dmem_rdata_o[gi]),
            .fpga_dmem_rvalid_o                 (fpga_dmem_rvalid_o[gi]),

            .fpga_irom_rd_en_i                  (fpga_irom_rd_en_i[gi]),
            .fpga_irom_wr_en_i                  (fpga_irom_wr_en_i[gi]),
            .fpga_irom_addr_i                   (fpga_irom_addr_i[gi]),
            .fpga_irom_wdata_i                  (fpga_irom_wdata_i[gi]),
            .fpga_irom_rdata_o                  (fpga_irom_rdata_o[gi]),
            .fpga_irom_rvalid_o                 (fpga_irom_rvalid_o[gi])
`endif
        );

        gumbel_random_generator #(
            .U(U),
            .D(DMEM_DATA_W)
        ) inst_rg (
`ifdef AMARA_ASIC
    .uniform_samples(uniform_samples[gi]),
`endif
            .clk                    (clk),
            .rst                    (rst),
            .gumbel_valid_hso       (grg_valid),
            .gumbel_o               (grg_noise_value)
        );

        gumbel_sampler #(
            .U(U),
            .N(N),
            .MIDX_W(LLMEM_DATA_W),
            .VID_W(LLMEM_ADDR_W),
            .EVAL_W(DMEM_DATA_W)
        ) inst_su (
`ifdef AMARA_ASIC
    .cfg_t_coeff_config(cfg_t_coeff_config[gi]),
    .cfg_max_config(cfg_max_config[gi]),
    .cfg_batch_offset_config(cfg_batch_offset_config[gi]),
    .cfg_batch_mask_config(cfg_batch_mask_config[gi]),
`endif
            .clk(clk),
            .rst(rst),
            .comb_flag_i                    (topsche_comb_flag[gi]),
            .ready_hso                      (sampler_ready),
            .energy_valid_hsi               (vunit_valid),
            .gumbel_valid_hsi               (grg_valid),
            .phase_end_ic                   (vunit_phase_end),
            .with_vid_ic                    (vunit_with_vid),
            .vid_ic                         (vunit_local_vid),
            .batch_ic                       (vunit_batch),
            .gumbel_i                       (grg_noise_value),
            .energy_i                       (vunit_buf),
            .sample_index_o                 (sampler_index),
            .sample_vid_o                   (sampler_vid),
            .sample_phase_end_o             (sampler_phase_end),
            .sample_valid_hso               (sampler_valid),
            .sort_ready_hsi                 (sort_ready)
        );

        global_sort #(
            .U(U),
            .LLMEM_ADDRW(LLMEM_ADDR_W),
            .MIDX_W(LLMEM_DATA_W),
            .GLMEM_ADDRW(GLMEM_ADDR_W)
        ) inst_sort (
            .clk(clk),
            .rst(rst),
            .comb_flag_in               (topsche_comb_flag[gi]),
            .sampler_valid_hsi          (sampler_valid),
            .sort_ready_hso             (sort_ready),
            .local_vid_in               (sampler_vid),
            .sample_result_in           (sampler_index),
            .phase_end_in               (sampler_phase_end),
            .phase_reset_in             (topsche_phase_change_ready),

            .local_req_out              (sort_req_l),
            .local_addr_out             (sort_addr_l),
            .local_data_out             (sort_data_l),
            .local_grant_in             (sort_grant_l),
            .dtt_data_in                (sort_dttdata),

            .global_req_out             (sort_req_g),
            .global_addr_out            (sort_addr_g),
            .global_data_out            (sort_data_g),
            .global_grant_in            (sort_grant_g),

            .phase_finish               (sort_block_phase_finish[gi])
        );
    end

endgenerate

// `ifndef SYNTHESIS
// // simulation-only helpers: read internal signals by runtime indices
//     function automatic logic get_instr_valid(int b, int u);
//         get_instr_valid = gen_block[b].inst_cu.gen_variable_unit[u].energy_pair.instr_valid_ic;
//     endfunction

//     function automatic logic [`INSTR_WIDTH-1:0] get_instruction(int b, int u);
//         get_instruction = gen_block[b].inst_cu.gen_variable_unit[u].energy_pair.instruction_ic;
//     endfunction
// `endif


`ifndef SYNTHESIS
longint unsigned prof_top_cycles,prof_tail,prof_rx_busy,prof_owner_wait;
always @(posedge clk) begin
    if(rst) begin prof_top_cycles=0;prof_tail=0;prof_rx_busy=0;prof_owner_wait=0;end
    else begin
        prof_top_cycles++;
`ifdef FIRST_READ_MC
        if((&sort_block_phase_finish) && !mc_idle) prof_tail++;
        if(|(mc_rx_valid & ~mc_rx_commit)) prof_rx_busy++;
`endif
        if(|(sort_req_g_flat & ~sort_grant_g_flat)) prof_owner_wait++;
    end
end
final $display("[Top Profile] cycles=%0d phase_tail=%0d rx_write_wait_wall_cycles=%0d owner_publish_wait_wall_cycles=%0d",
    prof_top_cycles,prof_tail,prof_rx_busy,prof_owner_wait);
`endif
endmodule
