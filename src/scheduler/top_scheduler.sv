module top_scheduler #(
    parameter B = 2, // Cannot set to 1 becuase the implementation writing (Size-changing cast to zero... of $clog2(B)')
    parameter U = 4
    // parameter VID_W = 12,
    // parameter PC_W = 14
) (
    `ifdef AMARA_ASIC
    input logic [B-1:0][U-1:0] cfg_comb,
    input logic [15:0] cfg_phases,
`endif
    input clk,
    input rst,

    input logic  [B-1:0]                    sub_phase_finish_i,
    // output logic [B-1:0][U-1:0][PC_W-1:0]   phase_maxpc_o,
    // output logic [B-1:0][U-1:0][VID_W-1:0]  phase_lastvid_o,

    output logic [B-1:0][U-1:0]             comb_flag_o,

    output logic phase_change_ready_flag_o /* verilator public */,
    output logic phase_fullcycle_flag_o
`ifdef NEW_LMEM
    ,
    output logic [15:0] phase_o,
    output logic round_phase_o
`endif
);

localparam LOG_MAX_PHASE_NUM        = 16;
// localparam MAXPC_ENTRY_NUM          = U * B * (1 << LOG_MAX_PHASE_NUM);
// NOTE: ENTRY_NUM(volume) of maxpc lut:    #variable_unit(#block_num * #comb_size) * #phases. MAX: 4+dep_group_num.
// localparam MERGE_COEFFICIENT        = U; 
// NOTE: MERGE:     for each phase, we need to read (U * B) entries from maxpc lut. The parallelism of reading process is marked through 'MERGE_COEFFICIENT'. I think this coefficient should be a factor of U * B.
// localparam MAXPC_LUT_ADDR_WIDTH     = $clog2(MAXPC_ENTRY_NUM / MERGE_COEFFICIENT);
// localparam MAXPC_LUT_DATA_WIDTH     = PC_W + VID_W;
// NOTE: Content of MAXPC LUT:  the last pc value, and the last vid value for "phase finish check" module. the maxpc lut stores maxpc value (14bit) and the last vid value (10bit).
// localparam BUFFER_CNT_WIDTH         = $clog2(U * B / MERGE_COEFFICIENT); 

///////////////////////////////////////////////////////////////
//--------------------------- csr def and output ---------------------------//

logic [U-1:0] comb_flag_csr [0:B-1]/* verilator public */;
// this signal is provided by top_scheduler to energy_schedulers. TODO: the write-in of comb_flag csr.
logic [LOG_MAX_PHASE_NUM-1:0] phase_number_csr /* verilator public */;
// to tell scheduler the total number of phases. set the max value of 'phase' to 16. TODO: the write-in of phase_number csr.

`ifdef AMARA_ASIC
for (genvar k=0;k<B;k++) assign comb_flag_csr[k]=cfg_comb[k];
assign phase_number_csr=cfg_phases;
`endif
always_comb begin
    for (int i = 0; i < B; i++) begin
        comb_flag_o[i] = comb_flag_csr[i];
    end
end
///////////////////////////////////////////////////////////////

///////////////////////////////////////////////////////////////
// ram_model #(
//     .ADDR_WIDTH(MAXPC_LUT_ADDR_WIDTH),
//     .T(logic [MERGE_COEFFICIENT-1:0][MAXPC_LUT_DATA_WIDTH-1:0]) 
// ) inst_maxpc_lut (
//     .clk(clk),
//     .addr(maxpc_lut_addr),
//     .en(maxpc_lut_en),
//     .we(1'b0),
//     .din('h0),
//     // TODO: the loading of maxpc lut.
//     .dout(maxpc_lut_dout)
// );

// logic maxpc_lut_en;
// logic [MAXPC_LUT_ADDR_WIDTH-1:0] maxpc_lut_addr; 
// logic [MERGE_COEFFICIENT-1:0][MAXPC_LUT_DATA_WIDTH-1:0] maxpc_lut_dout;
// ///////////////////////////////////////////////////////////////
// // NOTE: the burst bandwidth of maxpc can be large, but we can use a combination of ram and reg_buffer to balance the storage overhead and the bandwidth requirement.
// // NOTE: the allocation of maxpc_lut: higher bits encodes 'phases', lower bits encodes 'variable block/merge coef', then the variable unit' combination.
// // refer to 'localparam MAXPC_ENTRY_NUM = U * B * (1 << LOG_MAX_PHASE_NUM);' 

// logic startup_state_reg;
// logic initial_trigger_flag;
// // NOTE: the logic of first phase start is a bit different: the first time the buffer is ready, the current_phase register should not be changed. "Initial Trigger" means the first time the BUFFER is ready and data should be loaded to REG.
// logic buffer_ready_flag;
// logic processor_ready_flag;
// logic phase_change_ready_flag;

// assign initial_trigger_flag = !startup_state_reg && buffer_ready_flag;
// always_ff @(posedge clk or posedge rst) begin // startup_state_reg
//     if (rst) begin
//         startup_state_reg <= 1'b0;
//     end
//     else if (initial_trigger_flag) begin
//         startup_state_reg <= 1'b1;
//     end
// end


logic [LOG_MAX_PHASE_NUM-1:0] current_phase;
logic [LOG_MAX_PHASE_NUM-1:0] next_phase;
always_comb begin // next_phase 
    next_phase = current_phase + 'h1;
    if (next_phase == phase_number_csr) begin
        next_phase = 'h0;
    end
end
always_ff @(posedge clk or posedge rst) begin // current_phase
    if (rst) begin
        current_phase <= 'h0;
    end
    else if (phase_change_ready_flag_o) begin
        current_phase <= next_phase;
    end
end

`ifdef NEW_LMEM
logic round_phase;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        round_phase <= 1'b0;
    end
    else if (phase_fullcycle_flag_o) begin
        round_phase <= ~round_phase;
    end
end
`endif

// //--------------------------- Buffer the output of maxpc_lut ---------------------------//
// logic [MAXPC_LUT_DATA_WIDTH-1:0] maxpc_buffer [0:B-1][0:U-1];
// // MAXPC_BUFFER is used to pre-load the maxpc value for next phase, to reduce the read latency.
// logic [MAXPC_LUT_DATA_WIDTH-1:0] maxpc_reg [0:B-1][0:U-1];
// // MAXPC_REG is real signal source of phase_max, and phase_lastvid used in variable_units.

// logic maxpc_buffer_state;
// // 0: buffer is not ready, 1: buffer is ready.
// logic [BUFFER_CNT_WIDTH-1:0] maxpc_buffer_cnt;
// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         maxpc_buffer_state <= 1'b0;
//         maxpc_buffer_cnt <= 'b0;
//     end
//     else if (maxpc_buffer_state == 1'b0) begin // not ready and loading
//         if (maxpc_buffer_cnt == BUFFER_CNT_WIDTH'(U * B / MERGE_COEFFICIENT-1)) begin
//             maxpc_buffer_state <= 1'b1;
//             maxpc_buffer_cnt <= 'h0;
//         end
//         else begin
//             maxpc_buffer_state <= 1'b0;
//             maxpc_buffer_cnt <= maxpc_buffer_cnt + 'h1;
//         end
//     end
//     else if (maxpc_buffer_state == 1'b1) begin
//         if (phase_change_ready_flag || initial_trigger_flag) begin
//             maxpc_buffer_state <= 1'b0;
//             maxpc_buffer_cnt <= 'h0;
//         end
//         else begin
//             maxpc_buffer_state <= 1'b1;
//             maxpc_buffer_cnt <= 'h0;
//         end
//     end
// end


// generate // maxpc_lut_en, maxpc_lut_addr
//     if (BUFFER_CNT_WIDTH == $clog2(U)) begin : degrade_addr_gen
//         logic [MAXPC_LUT_ADDR_WIDTH-BUFFER_CNT_WIDTH-1:0] maxpc_lut_addr_hbits;
//         logic [$clog2(U)-1:0] maxpc_lut_addr_lbits;
//         always_comb begin
//             maxpc_lut_en = 1'b0;
//             maxpc_lut_addr = 'h0;
//             maxpc_lut_addr_lbits = 'h0;
//             maxpc_lut_addr_hbits = 'h0;
//             // FIXMECHECK: if not intiallize => Latch inferred for signal 'degrade_addr_gen.maxpc_lut_addr_lbits' (not all control paths of combinational always assign a value)

//             if (maxpc_buffer_state == 1'b0) begin
//                 maxpc_lut_en = 1'b1;
//                 maxpc_lut_addr_lbits = $clog2(U)'(maxpc_buffer_cnt % U);
//                 maxpc_lut_addr_hbits = (MAXPC_LUT_ADDR_WIDTH - BUFFER_CNT_WIDTH)'(next_phase);
//                 maxpc_lut_addr = {maxpc_lut_addr_hbits, maxpc_lut_addr_lbits};
//             end
//         end
//     end
//     else if (BUFFER_CNT_WIDTH > $clog2(U)) begin : normal_addr_gen
//         logic [MAXPC_LUT_ADDR_WIDTH-BUFFER_CNT_WIDTH-1:0] maxpc_lut_addr_hbits;
//         logic [BUFFER_CNT_WIDTH - $clog2(U)-1:0] maxpc_lut_addr_mbits;
//         logic [$clog2(U)-1:0] maxpc_lut_addr_lbits;
//         always_comb begin
//             maxpc_lut_en = 1'b0;
//             maxpc_lut_addr = 'h0;
//             maxpc_lut_addr_lbits = 'h0;
//             maxpc_lut_addr_mbits = 'h0;
//             maxpc_lut_addr_hbits = 'h0;

//             if (maxpc_buffer_state == 1'b0) begin
//                 maxpc_lut_en = 1'b1;
//                 maxpc_lut_addr_lbits = $clog2(U)'(maxpc_buffer_cnt % U);
//                 maxpc_lut_addr_mbits = (BUFFER_CNT_WIDTH - $clog2(U))'(maxpc_buffer_cnt >> $clog2(U));
//                 maxpc_lut_addr_hbits = (MAXPC_LUT_ADDR_WIDTH - BUFFER_CNT_WIDTH)'(next_phase);
//                 maxpc_lut_addr = {maxpc_lut_addr_hbits, maxpc_lut_addr_mbits, maxpc_lut_addr_lbits};
//             end
//         end
//     end
// endgenerate
// logic [MAXPC_LUT_ADDR_WIDTH-BUFFER_CNT_WIDTH-1:0] maxpc_lut_addr_hbits;
// logic [BUFFER_CNT_WIDTH-1:0] maxpc_lut_addr_lbits;
// always_comb begin
//     maxpc_lut_en = 1'b0;
//     maxpc_lut_addr = 'h0;
//     maxpc_lut_addr_hbits = 'h0;
//     maxpc_lut_addr_lbits = 'h0;
//     if (maxpc_buffer_state == 1'b0) begin
//         maxpc_lut_en = 1'b1;
//         maxpc_lut_addr_lbits = BUFFER_CNT_WIDTH'(maxpc_buffer_cnt);
//         maxpc_lut_addr_hbits = (MAXPC_LUT_ADDR_WIDTH - BUFFER_CNT_WIDTH)'(next_phase);
//         maxpc_lut_addr = {maxpc_lut_addr_hbits, maxpc_lut_addr_lbits};
//     end
// end

//--------------------------- the write-in of maxpc_buffer (delayed control) ---------------------------//
// NOTE: source: maxpc_lut_dout

// logic maxpc_buffer_state_d1;
// logic [BUFFER_CNT_WIDTH-1:0] maxpc_buffer_cnt_d1;
// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         maxpc_buffer_state_d1 <= 1'b0;
//         maxpc_buffer_cnt_d1 <= 'b0;
//     end
//     else begin
//         maxpc_buffer_state_d1 <= maxpc_buffer_state;
//         maxpc_buffer_cnt_d1 <= maxpc_buffer_cnt;
//     end
// end

// logic [MAXPC_LUT_DATA_WIDTH-1:0] maxpc_buffer_next [0:B*U-1];
// logic [(1<<BUFFER_CNT_WIDTH)-1:0] maxpc_buffer_next_selected ;
// // NOTE: selected signal is reused "MERGE_COEFFICIENT" times.
// // ---- **** ---- ----
// binary_decoder #(
//     .ADDR_WIDTH(BUFFER_CNT_WIDTH)
// ) inst_decoder (
//     .addr(maxpc_buffer_cnt_d1),
//     .en(!maxpc_buffer_state_d1),
//     .y(maxpc_buffer_next_selected)
// );

// always_comb begin
//     for (int i = 0; i < B*U/MERGE_COEFFICIENT; i++) begin
//         for (int j = 0; j < MERGE_COEFFICIENT; j++) begin
//             maxpc_buffer_next[i*MERGE_COEFFICIENT+j] = maxpc_buffer_next_selected[i] ? maxpc_lut_dout[j] : maxpc_buffer[i][j];
//         end
//     end
// end

// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         for (int i = 0; i < B; i++) begin
//             for (int j = 0; j < U; j++) begin
//                 maxpc_buffer[i][j] <= 'h0;
//             end
//         end
//     end
//     else if (maxpc_buffer_state_d1 == 1'b0) begin
//         // for (int i = 0; i < MERGE_COEFFICIENT; i++) begin
//             // maxpc_buffer[
//             //     $clog2(B)'(maxpc_buffer_cnt_d1 >> $clog2(U) * MERGE_COEFFICIENT + i)
//             // ][
//             //     $clog2(U)'(maxpc_buffer_cnt_d1 % U)
//             // ] <= maxpc_lut_dout[i];
//         // end
//         for (int i = 0; i < B; i++) begin
//             for (int j = 0; j < U; j++) begin
//                 maxpc_buffer[i][j] <= maxpc_buffer_next[i*MERGE_COEFFICIENT+j];
//             end
//         end
//     end
// end

// //--------------------------- the write-in of MAXPC_REG ---------------------------//

// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         for (int i = 0; i < B; i++) begin
//             for (int j = 0; j < U; j++) begin
//                 maxpc_reg[i][j] <= 'h0;
//             end
//         end
//     end
//     else if (phase_change_ready_flag || initial_trigger_flag) begin
//         for (int i = 0; i < B; i++) begin
//             for (int j = 0; j < U; j++) begin
//                 maxpc_reg[i][j] <= maxpc_buffer[i][j];
//             end
//         end
//     end
// end

// //--------------------------- phase_check_control output ---------------------------//
// always_comb begin
//     for (int i = 0; i < B; i++) begin
//         for (int j = 0; j < U; j++) begin
//             phase_maxpc_o[i][j] = maxpc_reg[i][j][13:0];
//             phase_lastvid_o[i][j] = maxpc_reg[i][j][23:14];
//         end
//     end
// end

//--------------------------- phase decide assignment  ---------------------------//
// NOTE: the phase change condition: 1. all variable units have finished the current phase (reach the maxpc of current phase). 2. global memory is not busy (to avoid too many write requests to global memory). 3. the maxpc buffer is ready 

// source of "processor_ready" (all_vunit_phase_finish)
logic all_vunit_phase_finish;
assign all_vunit_phase_finish = &sub_phase_finish_i;

// phase decide assignment
// assign buffer_ready_flag = maxpc_buffer_state && maxpc_buffer_state_d1;
logic processor_ready_flag;
assign processor_ready_flag = all_vunit_phase_finish ;
// assign phase_change_ready_flag = buffer_ready_flag && processor_ready_flag;

assign phase_change_ready_flag_o = processor_ready_flag;//phase_change_ready_flag;
assign phase_fullcycle_flag_o = phase_change_ready_flag_o && (next_phase == 'h0);
`ifdef NEW_LMEM
assign phase_o = current_phase;
assign round_phase_o = round_phase;
`endif

endmodule
