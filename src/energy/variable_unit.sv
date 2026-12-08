//--------------------------- variable_unit ---------------------------//
// author   : Zhan Chen
// create   : 2025-7-14
// lastEdit : 2025-11-6
// describe : the original name is "dep_group", means a fine-grained single-energy-unit group. The smallest abstract level to map 'variable' onto it. A dep_group contains 4 single-energy-units, a.k.a. minimum variable block.
// we change the name of "dep_group" to "variable_block". to increase the utility of irregular models, we set the size of variable block to 2 single-energy-unit instead of 4.

module variable_unit #(
    parameter SINGLE_UNIT_NUM = 2,
    parameter DATA_MEM_ADDR_WIDTH = 13,
    parameter DATA_MEM_DATA_WIDTH = 16, // the same data width of "energy"
    parameter LABEL_MEM_ADDR_WIDTH = 12, // the size of local_vid index is identical to the size of label memory address
    parameter LABEL_MEM_DATA_WIDTH = 8, // the size of label is identical to the width of label memory data
    parameter GLOBAL_LABEL_MEM_ADDR_WIDTH = 12,
    parameter GLOBAL_LABEL_MEM_DATA_WIDTH = 8
)(
    `ifdef AMARA_ASIC
    input logic [LABEL_MEM_DATA_WIDTH-1:0] cfg_csr_batch_size,
    input logic [1:0] cfg_csr_batch_mask,
    input logic [1:0] cfg_csr_batch_offset,
    input logic [SINGLE_UNIT_NUM-1:0][LABEL_MEM_DATA_WIDTH-1:0] cfg_csr_label_id,
`endif
    input clk,
    input rst,
    //--------------------------- control signal ---------------------------//
    input logic [`INSTR_WIDTH-1:0]      instruction_ic /* verilator public */,
    input logic                         instr_valid_ic /* verilator public */,
    //--------------------------- memory interface ---------------------------//
    output logic                                                datamem_rd_omc,
    output logic [DATA_MEM_ADDR_WIDTH-1:0]                      datamem_addr_omc,
    input logic [SINGLE_UNIT_NUM-1:0][DATA_MEM_DATA_WIDTH-1:0]  datamem_data_im,
    // input logic datamem_access_valid_imc, // not used because datamem is always ready to read
    output logic                                                llmem_rd_omc,
    output logic [LABEL_MEM_ADDR_WIDTH-1:0]                     llmem_addr_omc,
`ifdef NEW_LMEM
    output logic                                                llmem_wr_omc,
    output logic [LABEL_MEM_ADDR_WIDTH-1:0]                     llmem_wr_addr_omc,
    output logic [37:0]                                         llmem_wr_data_omc,
`endif
`ifdef NEW_LMEM
    input logic [37:0]                                          llmem_data_im,
`else
    input logic [LABEL_MEM_DATA_WIDTH-1:0]                      llmem_data_im,
`endif
    input logic                                                 llmem_access_valid_imc,
`ifdef NEW_LMEM
    input logic                                                 llmem_wr_grant_imc,
`endif
    output logic                                                glmem_rd_omc,
    output logic [GLOBAL_LABEL_MEM_ADDR_WIDTH-1:0]              glmem_addr_omc,
    input logic [GLOBAL_LABEL_MEM_DATA_WIDTH-1:0]               glmem_data_im,
    input logic                                                 glmem_access_valid_imc,
`ifdef NEW_LMEM
    input logic [15:0]                                          phase_in,
    input logic                                                 round_phase_in,
`endif
    //--------------------------- outfront ---------------------------//
    output logic instr_supply_stall_of,
    //--------------------------- inbanck ---------------------------//
    // input logic sampler_busy_ib,
    output logic [SINGLE_UNIT_NUM-1:0] hs_valid_oc /* verilator public */,
    output logic hs_valid2_oc /* verilator public */,
    input logic  hs_ready_ic,
    //--------------------------- data output ---------------------------//
    output logic                                phase_end_oc /* verilator public */,
    output logic                                with_vid_oc /* verilator public */,
    output logic [LABEL_MEM_ADDR_WIDTH-1:0]     vid_oc /* verilator public */,
    output logic [LABEL_MEM_DATA_WIDTH-1:0]     batch_oc /* verilator public */,
    output logic unsigned [SINGLE_UNIT_NUM-1:0][DATA_MEM_DATA_WIDTH-1:0] energy_buf_o /* verilator public */

);

logic hs_valid_oc_single;
logic hs_valid_oc_geonly;
logic hs_valid_oc_lackone;
// hs_valid_doubling
always_comb begin
    hs_valid_oc = {SINGLE_UNIT_NUM{hs_valid_oc_single}};
    if (hs_valid_oc_lackone) begin
        hs_valid_oc[SINGLE_UNIT_NUM-1] = 1'b0;
    end
end

//--------------------------- csr register ---------------------------//
logic [LABEL_MEM_DATA_WIDTH-1:0]    csr_batch_size /* verilator public */;
`ifdef AMARA_ASIC
assign csr_batch_size=cfg_csr_batch_size;
`endif
logic [1:0]                         csr_batch_mask /* verilator public */;
`ifdef AMARA_ASIC
assign csr_batch_mask=cfg_csr_batch_mask;
`endif
logic [1:0]                         csr_batch_offset /* verilator public */;
`ifdef AMARA_ASIC
assign csr_batch_offset=cfg_csr_batch_offset;
`endif

logic [LABEL_MEM_DATA_WIDTH-1:0] csr_label_id [0:SINGLE_UNIT_NUM-1] /* verilator public */;
`ifdef AMARA_ASIC
for (genvar k=0;k<SINGLE_UNIT_NUM;k++) assign csr_label_id[k]=cfg_csr_label_id[k];
`endif
// TODO: setup input port to write in the csr register.
// TODO: can set "energy unit forbidden" state along with csr registers. (then this single label index cannot be sampled)

//--------------------------- ctrl_pipeline ---------------------------//
logic                           fetch_notgrant_flag;
logic                           stall;
assign instr_supply_stall_of = stall;
logic                           F_en;
logic [`ID_ADDR_H-`ID_ADDR_L:0] F_address;
logic                           O_is_read;
logic [`ID_ADDR_H-`ID_ADDR_L:0] O_read_base_address;
logic                           O_is_model;
logic [1:0]                     O_model_type;
logic                           O_is_regoffset;
logic [3:0]                     O_ropr;
logic                           O_ALU_decision;
logic                           O_ftmp_and_label;
logic                           O_ftmp_and_nlabel;
logic                           O_ftmp_and_curr_label;
logic                           O_ftmp_and_ncurr_label;
logic                           O_ftmp_relay;
logic                           O_load_label;
logic                           O_use_label_reg;
logic                           O_batch_up;
logic                           O_var_clear;
logic                           R_en;
logic                           R_ALU_decision;
logic                           EA_finish;
logic                           EA_act;
logic                           EB_phase_end;
logic                           EB_batchfin;
logic                           EB_varfin;
logic [LABEL_MEM_ADDR_WIDTH-1:0] EB_vid;
ctrl_pipeline #(.LOCAL_LABEL_ADDR_WIDTH(LABEL_MEM_ADDR_WIDTH)) inst_ctrl_pipeline (
    .clk                        (clk),
    .rst                        (rst),
    .stall_out                  (stall),
    .instruction_in             (instruction_ic),
    .instruction_valid_in       (instr_valid_ic),
    .fetch_en_out               (F_en),
    .fetch_address_out          (F_address),
    .op_is_read_out             (O_is_read),
    .op_read_base_address_out   (O_read_base_address),
    .op_is_model_out            (O_is_model),
    .op_model_type_out          (O_model_type),
    .op_is_regoffset_out        (O_is_regoffset),
    .op_ropr_out                (O_ropr),
    .op_decision_out            (O_ALU_decision),
    .op_ftmp_and_label_out      (O_ftmp_and_label),
    .op_ftmp_and_nlabel_out     (O_ftmp_and_nlabel),
    .op_ftmp_and_curr_label_out (O_ftmp_and_curr_label),
    .op_ftmp_and_ncurr_label_out(O_ftmp_and_ncurr_label),
    .op_ftmp_relay_out          (O_ftmp_relay),
    .op_load_label_out          (O_load_label),
    .op_use_label_reg_out       (O_use_label_reg),
    .op_batch_up_out            (O_batch_up),
    .op_var_clear_out           (O_var_clear),
    .read_en_out                (R_en),
    .read_by_decision_out       (R_ALU_decision),
    .energy_accum_finish_out    (EA_finish),
    .energy_accum_act_out       (EA_act),
    .energy_buf_phase_end_out   (EB_phase_end),
    .energy_buf_batchfin_out    (EB_batchfin),
    .energy_buf_varfin_out      (EB_varfin),
    .energy_buf_vid_out         (EB_vid),
    .hs_valid                   (hs_valid_oc_single),
    .hs_valid2                  (hs_valid_oc_geonly),
    .hs_valid_lackone           (hs_valid_oc_lackone),
    .hs_ready                   (hs_ready_ic),
    .fetch_notgrant_in          (fetch_notgrant_flag)
);

assign hs_valid2_oc = hs_valid_oc_geonly;

//--------------------------- c-unit ---------------------------//

logic [LABEL_MEM_DATA_WIDTH-1:0]    O_fetch_d;
logic [SINGLE_UNIT_NUM-1:0][LABEL_MEM_DATA_WIDTH-1:0] O_current_label;
logic [SINGLE_UNIT_NUM-1:0]         R_decision_result;
logic [DATA_MEM_ADDR_WIDTH-1:0]     R_offset_address;
logic [DATA_MEM_DATA_WIDTH-1:0]     R_penergy [0:SINGLE_UNIT_NUM-1];
logic                               E_read_sel;
logic [DATA_MEM_DATA_WIDTH-1:0]     E_penergy [0:SINGLE_UNIT_NUM-1];
logic [DATA_MEM_DATA_WIDTH-1:0]     E_energy [0:SINGLE_UNIT_NUM-1];

fetch_mem_c #(
    .LABEL_ADDR_WIDTH(LABEL_MEM_ADDR_WIDTH),
    .GLOBAL_ADDR_WIDTH(GLOBAL_LABEL_MEM_ADDR_WIDTH),
    .LABEL_WIDTH(LABEL_MEM_DATA_WIDTH)
) inst_fetch_c (
    .clk                                (clk),
    .rst                                (rst),
    .stall                              (stall),
    .fetch_notgrant_outctrl             (fetch_notgrant_flag),
    .en_in                              (F_en),
    .address_in                         (F_address),
`ifdef NEW_LMEM
    .phase_in                           (phase_in),
    .round_state_in                     (round_phase_in),
    .write_grant_label_outmem           (llmem_wr_grant_imc),
    .enwrite_label_outmem               (llmem_wr_omc),
    .write_laddr_outmem                 (llmem_wr_addr_omc),
    .write_label_outmem                 (llmem_wr_data_omc),
`endif
    .access_valid_label_inmem           (llmem_access_valid_imc),
    .access_valid_global_label_inmem    (glmem_access_valid_imc),
    .enread_label_outmem                (llmem_rd_omc),
    .enread_global_label_outmem         (glmem_rd_omc),
    .read_laddr_outmem                  (llmem_addr_omc),
    .read_gaddr_outmem                  (glmem_addr_omc),
    .dllmem_inmem                       (llmem_data_im),
    .dglmem_inmem                       (glmem_data_im),
    .d_out                              (O_fetch_d)
);

process_op_c #(
    .DATA_MEM_ADDR_WIDTH(DATA_MEM_ADDR_WIDTH),
    .LABEL_WIDTH(LABEL_MEM_DATA_WIDTH)
) inst_op_c (
    .clk                    (clk),
    .rst                    (rst),
    .stall                  (stall),
    .batch_size_config      (csr_batch_size),
    .batch_mask_config      (csr_batch_mask),
    .batch_offset_config    (csr_batch_offset),
    .fetched_in             (O_fetch_d),
    .is_read_in             (O_is_read),
    .read_base_address_in   (O_read_base_address),
    .is_regoffset_in        (O_is_regoffset),
    .ropr_in                (O_ropr),
    .load_label_in          (O_load_label),
    .use_label_reg_in       (O_use_label_reg),
    .batch_up_in            (O_batch_up),
    .var_clear_in           (O_var_clear),
    .offset_address_out     (R_offset_address),
    .current_label_out      (O_current_label)
);

read_data_c #(
    .DATAMEM_ADDR_WIDTH(DATA_MEM_ADDR_WIDTH)
) inst_read_c (
    .clk                    (clk),
    .rst                    (rst),
    .stall                  (stall),
    .read_data_addr_in      (R_offset_address),
    .en_in                  (R_en),
    // .en_decision_in         (R_ALU_decision),
    .enread_data_outmem     (datamem_rd_omc),
    .read_addr_outmem       (datamem_addr_omc),
    .read_sel_outctrl       (E_read_sel)
);

energy_buffer_c #(
    .LOCAL_VID_WIDTH(LABEL_MEM_ADDR_WIDTH),
    .LABEL_WIDTH(LABEL_MEM_DATA_WIDTH)
) inst_buf_c (
    .clk                (clk),
    .rst                (rst),
    .stall              (stall),
    .batch_size_config  (csr_batch_size),
    .phase_end_in       (EB_phase_end),
    .vid_in             (EB_vid),
    .batchfin_in        (EB_batchfin),
    .varfin_in          (EB_varfin),
    .phase_end_out      (phase_end_oc), // output signal
    .with_vid_out       (with_vid_oc), // output signal
    .vid_out            (vid_oc), // output signal
    .batch_out          (batch_oc) // output signal
);

genvar gi;
generate
    for (gi = 0; gi < SINGLE_UNIT_NUM; gi = gi + 1) begin : gen_n_units
        process_op_n #(
            .MAX_LABEL_INDEX(LABEL_MEM_DATA_WIDTH),
            .ENERGY_DATA_WIDTH(DATA_MEM_DATA_WIDTH)
        ) inst_op_n (
            .clk                (clk),
            .rst                (rst),
            .stall              (stall),
            .is_model_in        (O_is_model),
            .model_type_in      (O_model_type),
            .is_decision_in     (O_ALU_decision),
            .is_ftmp_and_label_in (O_ftmp_and_label),
            .is_ftmp_and_nlabel_in(O_ftmp_and_nlabel),
            .is_ftmp_and_curr_label_in (O_ftmp_and_curr_label),
            .is_ftmp_and_ncurr_label_in(O_ftmp_and_ncurr_label),
            .is_ftmp_relay_in     (O_ftmp_relay),
            .fetched_in         (O_fetch_d),
            .current_label_in   (O_current_label[gi]),
            .decision_out       (R_decision_result[gi]),
            .penergy_out        (R_penergy[gi])
        );

        read_data_n #(
            .DATAMEM_DATA_WIDTH(DATA_MEM_DATA_WIDTH)
        ) inst_read_n (
            .clk                (clk),
            .rst                (rst),
            .stall              (stall),
            .en_decision_in     (R_ALU_decision),
            .decision_in        (R_decision_result[gi]),
            .read_sel_inctrl    (E_read_sel),
            .ddatamem_indata    (datamem_data_im[gi]), //"E" signal
            .modelvalue_indata  (R_penergy[gi]),
            .d_outdata          (E_penergy[gi])
        );

        energy_accum_n #(
            .DATA_WIDTH(DATA_MEM_DATA_WIDTH)
        ) inst_accum_n (
            .clk            (clk),
            .rst            (rst),
            .stall          (stall),
            .penergy_in     (E_penergy[gi]),
            .act_in         (EA_act),
            .finish_in      (EA_finish),
            .energy_out     (E_energy[gi])
        );

        energy_buffer_n #(
            .DATA_WIDTH(DATA_MEM_DATA_WIDTH)
        ) inst_buf_n (
            .clk            (clk),
            .rst            (rst),
            .stall          (stall),
            .energy_in      (E_energy[gi]),
            .finish_in      (EB_batchfin || EB_varfin),
            .energy_buffer_out  (energy_buf_o[gi]) // output signal
        );
    end
endgenerate



`ifndef SYNTHESIS
// Exclusive stall classification: fetch has priority over SU backpressure.
longint unsigned prof_cycles,prof_fetch,prof_su,prof_local,prof_gl,prof_gl_blocked;
integer prof_gl_age,prof_gl_max;
longint unsigned prof_gl_events,prof_gl_sum;
always @(posedge clk) begin
    if (rst) begin
        prof_cycles=0;prof_fetch=0;prof_su=0;prof_local=0;prof_gl=0;
        prof_gl_blocked=0;prof_gl_age=0;prof_gl_max=0;prof_gl_events=0;prof_gl_sum=0;
    end else begin
        prof_cycles++;
        if (fetch_notgrant_flag) begin
            prof_fetch++;
            if (llmem_rd_omc && !llmem_access_valid_imc) prof_local++;
        end else if (stall) prof_su++;
        if (glmem_rd_omc) begin
            prof_gl++;prof_gl_age++;
            if (!glmem_access_valid_imc) prof_gl_blocked++;
            else begin
                prof_gl_events++;prof_gl_sum+=prof_gl_age;
                if (prof_gl_age>prof_gl_max) prof_gl_max=prof_gl_age;
                prof_gl_age=0;
            end
            end else if(prof_gl_age!=0) begin
                // Fast replicas resume via SRAM freshness rather than miss_done.
                prof_gl_events++;prof_gl_sum+=prof_gl_age;
                if(prof_gl_age>prof_gl_max) prof_gl_max=prof_gl_age;
                prof_gl_age=0;
            end
    end
end
final $display("[EU Profile] %m cycles=%0d fetch=%0d su=%0d local_conflict=%0d global_request_cycles=%0d global_blocked=%0d global_events=%0d global_latency_sum=%0d global_latency_max=%0d",
    prof_cycles,prof_fetch,prof_su,prof_local,prof_gl,prof_gl_blocked,prof_gl_events,prof_gl_sum,prof_gl_max);
`endif
endmodule
