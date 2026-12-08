module ctrl_pipeline #(
    parameter ADDR_WIDTH = `ID_ADDR_H - `ID_ADDR_L + 1,
    parameter LOCAL_LABEL_ADDR_WIDTH = ADDR_WIDTH - 1
) (
    input clk,
    input rst,
    output logic stall_out,

    input logic [`INSTR_WIDTH-1:0] instruction_in,
    input logic instruction_valid_in,

    output logic fetch_en_out,
    output logic [ADDR_WIDTH-1:0] fetch_address_out,
    output logic op_is_read_out,
    output logic [ADDR_WIDTH-1:0]op_read_base_address_out,
    output logic op_is_model_out,
    output logic [1:0] op_model_type_out,
    output logic op_is_regoffset_out,
    output logic [3:0] op_ropr_out,
    output logic op_decision_out,
    output logic op_ftmp_and_label_out,
    output logic op_ftmp_and_nlabel_out,
    output logic op_ftmp_and_curr_label_out,
    output logic op_ftmp_and_ncurr_label_out,
    output logic op_ftmp_relay_out,
    output logic op_load_label_out,
    output logic op_use_label_reg_out,
    output logic op_batch_up_out,
    output logic op_var_clear_out,
    output logic read_en_out,
    output logic read_by_decision_out,
    output logic energy_accum_finish_out,
    output logic energy_accum_act_out,
    output logic energy_buf_phase_end_out,
    output logic energy_buf_batchfin_out,
    output logic energy_buf_varfin_out,
    output logic [LOCAL_LABEL_ADDR_WIDTH-1:0] energy_buf_vid_out,

    output logic hs_valid,
    output logic hs_valid2,
    output logic hs_valid_lackone,
    input logic hs_ready,
    input logic fetch_notgrant_in
);

logic stall_buffer_valid;
logic stall_fetch_notgrant;
logic stall;
assign stall = stall_buffer_valid || stall_fetch_notgrant;
assign stall_out = stall;

//--------------------------- Decode ---------------------------//

logic [`ID_OP_H-`ID_OP_L:0] opcode;
assign opcode = instruction_in[`ID_OP_H:`ID_OP_L];

logic [`ID_IM_FUNC_H-`ID_IM_FUNC_L:0] func;
assign func = instruction_in[`ID_IM_FUNC_H:`ID_IM_FUNC_L];

logic [`ID_ADDR_H-`ID_ADDR_L:0] imm_addr;
assign imm_addr = instruction_in[`ID_ADDR_H:`ID_ADDR_L];

//--------------------------- Signal Used in following stages ---------------------------//

// address use same path: label mem addr / data base addr / write back addr, directly transporting imm_addr. (T_DATA / T_VID_WB) can count as 12 bit.
localparam AM_W = 2;
logic [AM_W-1:0] address_mode;
localparam ADDR_MODE_NONE   = 2'b00;
localparam ADDR_MODE_VID_WB = 2'b01;
localparam ADDR_MODE_LABEL  = 2'b10;
localparam ADDR_MODE_DATA   = 2'b11;
always_comb begin
    address_mode = ADDR_MODE_NONE;
    if (opcode == `OP_IM) begin
        if (func == `FUNC_SMOOTH_L || func == `FUNC_SMOOTH_Q || func == `FUNC_SMOOTH_P || func == `FUNC_QUBO) begin
            address_mode = ADDR_MODE_LABEL;
        end
        else if (func == `FUNC_SMOOTH_P_B || func == `FUNC_QUBO_B) begin
            address_mode = ADDR_MODE_LABEL;
        end
        else if (func == `FUNC_FTMP_AND_L || func == `FUNC_FTMP_AND_NL) begin
            address_mode = ADDR_MODE_LABEL;
        end
        else if (func == `FUNC_DATA || func == `FUNC_DATA_COND) begin
            address_mode = ADDR_MODE_DATA;
        end
    end
    else if (opcode == `OP_CTRL) begin
        if (func == `FUNC_CTRL_BATCH_FINISH || func == `FUNC_CTRL_ALL_FINISH) begin
            address_mode = ADDR_MODE_VID_WB;
        end
        else if (func == `FUNC_CTRL_LOAD_LABEL) begin
            address_mode = ADDR_MODE_LABEL;
        end
    end
    else if (opcode == `OP_R) begin
        address_mode = ADDR_MODE_LABEL;
    end
end

localparam OP_W = 3;
logic [OP_W-1:0] ALU_op;
// ALU_OP_ADDRESS is implicit in ADDR_MODE_DATA
localparam ALU_OP_NONE = 3'b000;
localparam ALU_OP_SMOOTH_L = 3'b100;
localparam ALU_OP_SMOOTH_Q = 3'b101;
localparam ALU_OP_SMOOTH_P = 3'b110;
localparam ALU_OP_QUBO = 3'b111;
localparam ALU_OP_OFFSET = 3'b001;
always_comb begin
    ALU_op = ALU_OP_NONE;
    if (opcode == `OP_R) begin
        ALU_op = ALU_OP_OFFSET;
    end
    else if (opcode == `OP_IM) begin
        case (func)
        `FUNC_SMOOTH_L: ALU_op = ALU_OP_SMOOTH_L;
        `FUNC_SMOOTH_Q: ALU_op = ALU_OP_SMOOTH_Q;
        `FUNC_SMOOTH_P: ALU_op = ALU_OP_SMOOTH_P;
        `FUNC_QUBO: ALU_op = ALU_OP_QUBO;
        `FUNC_SMOOTH_P_B: ALU_op = ALU_OP_SMOOTH_P;
        `FUNC_QUBO_B: ALU_op = ALU_OP_QUBO;
        default: ALU_op = ALU_OP_NONE;
        endcase
    end
end

logic ALU_decision;
always_comb begin
    ALU_decision = 1'b0;
    if (opcode == `OP_IM) begin
        if (func == `FUNC_SMOOTH_P_B || func == `FUNC_QUBO_B) begin
            ALU_decision = 1'b1;
        end
    end
end

localparam FTMP_OP_W = 3;
logic [FTMP_OP_W-1:0] ftmp_op;
localparam FTMP_OP_NONE        = 3'b000;
localparam FTMP_OP_AND_LABEL   = 3'b001;
localparam FTMP_OP_AND_NLABEL  = 3'b010;
localparam FTMP_OP_AND_CLABEL  = 3'b011;
localparam FTMP_OP_AND_NCLABEL = 3'b100;
localparam FTMP_OP_RELAY       = 3'b101;
always_comb begin
    ftmp_op = FTMP_OP_NONE;
    if (opcode == `OP_IM) begin
        case (func)
        `FUNC_FTMP_AND_L:   ftmp_op = FTMP_OP_AND_LABEL;
        `FUNC_FTMP_AND_NL:  ftmp_op = FTMP_OP_AND_NLABEL;
        `FUNC_FTMP_AND_CL:  ftmp_op = FTMP_OP_AND_CLABEL;
        `FUNC_FTMP_AND_NCL: ftmp_op = FTMP_OP_AND_NCLABEL;
        default: ftmp_op = FTMP_OP_NONE;
        endcase
    end
    else if (opcode == `OP_CTRL) begin
        if (func == `FUNC_CTRL_FTMP_RELAY) begin
            ftmp_op = FTMP_OP_RELAY;
        end
    end
end

localparam FM_W = 3;
logic [FM_W-1:0] finish_mode;
localparam FINISH_MODE_NONE         = 3'b000;
localparam FINISH_MODE_BATCH        = 3'b010;
localparam FINISH_MODE_VARIABLE     = 3'b011;
localparam FINISH_MODE_GE_ONLY      = 3'b100;
localparam FINISH_MODE_PHASE_END    = 3'b001;
localparam FINISH_MODE_VARIABLE_LO  = 3'b111;
// Lackone.
always_comb begin
    finish_mode = FINISH_MODE_NONE;
    if (opcode == `OP_CTRL) begin
        if (func == `FUNC_CTRL_BATCH_FINISH) begin
            finish_mode = FINISH_MODE_BATCH;
        end
        else if (func == `FUNC_CTRL_ALL_FINISH) begin
            finish_mode = FINISH_MODE_VARIABLE;
        end
        else if (func == `FUNC_CTRL_PHASE_END) begin
            finish_mode = FINISH_MODE_PHASE_END;
        end
        else if (func == `FUNC_CTRL_GE_FINISH) begin
            finish_mode = FINISH_MODE_GE_ONLY;
        end
        else if (func == `FUNC_CTRL_ALL_FINISH_L) begin
            finish_mode = FINISH_MODE_VARIABLE_LO;
        end
    end
end

logic load_label;
always_comb begin
    load_label = 1'b0;
    if (opcode == `OP_CTRL) begin
        if (func == `FUNC_CTRL_LOAD_LABEL) begin
            load_label = 1'b1;
        end
    end
end



//--------------------------- Signal Pipeline Output ---------------------------//
// Pipeline: F->O->R->(E-A,B)
// "F" stage has no prefix.

logic [AM_W-1:0] F_address_mode;
logic [ADDR_WIDTH-1:0] F_imm_addr;
logic [OP_W-1:0] F_ALU_op;
logic F_ALU_decision;
logic [FTMP_OP_W-1:0] F_ftmp_op;
logic [FM_W-1:0] F_finish_mode;
logic F_load_label;

always_comb begin
    if (instruction_valid_in) begin
        F_address_mode = address_mode;
        F_imm_addr = imm_addr;
        F_ALU_op = ALU_op;
        F_finish_mode = finish_mode;
        F_ALU_decision = ALU_decision;
        F_ftmp_op = ftmp_op;
        F_load_label = load_label;
    end
    else begin
        F_address_mode = ADDR_MODE_NONE;
        F_imm_addr = 'h0;
        F_ALU_op = ALU_OP_NONE;
        F_finish_mode = FINISH_MODE_NONE;
        F_ALU_decision = 1'b0;
        F_ftmp_op = FTMP_OP_NONE;
        F_load_label = 1'b0;
    end
end

logic [AM_W-1:0] O_address_mode;
logic [ADDR_WIDTH-1:0] O_imm_addr;
logic [OP_W-1:0] O_ALU_op;
logic O_ALU_decision;
logic [FTMP_OP_W-1:0] O_ftmp_op;
logic [3:0] O_ropr;
logic [FM_W-1:0] O_finish_mode;
logic O_load_label;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        O_address_mode <= ADDR_MODE_NONE;
        O_imm_addr <= 'h0;
        O_ALU_op <= ALU_OP_NONE;
        O_ALU_decision <= 1'b0;
        O_ftmp_op <= FTMP_OP_NONE;
        O_ropr <= 'h0;
        O_finish_mode <= FINISH_MODE_NONE;
        O_load_label <= 1'b0;
    end
    else if (stall) begin
        O_address_mode <= O_address_mode;
        O_imm_addr <= O_imm_addr;
        O_ALU_op <= O_ALU_op;
        O_ALU_decision <= O_ALU_decision;
        O_ftmp_op <= O_ftmp_op;
        O_ropr <= O_ropr;
        O_finish_mode <= O_finish_mode;
        O_load_label <= O_load_label;
    end
    else begin
        O_address_mode <= F_address_mode;
        O_imm_addr <= F_imm_addr;
        O_ALU_op <= F_ALU_op;
        O_ALU_decision <= F_ALU_decision;
        O_ftmp_op <= F_ftmp_op;
        O_ropr <= func[3:0];
        O_finish_mode <= F_finish_mode;
        O_load_label <= F_load_label;
    end
end

logic use_label_reg_hold;
logic O_model_eval;
assign O_model_eval = (O_ALU_op == ALU_OP_SMOOTH_L || O_ALU_op == ALU_OP_SMOOTH_Q || O_ALU_op == ALU_OP_SMOOTH_P || O_ALU_op == ALU_OP_QUBO);

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        use_label_reg_hold <= 1'b0;
    end
    else if (stall) begin
        use_label_reg_hold <= use_label_reg_hold;
    end
    else begin
        if (O_model_eval && use_label_reg_hold) begin
            use_label_reg_hold <= 1'b0;
        end
        if (O_load_label) begin
            use_label_reg_hold <= 1'b1;
        end
    end
end

logic R_ALU_decision;
logic [AM_W-1:0] R_address_mode;
logic [FM_W-1:0] R_finish_mode;
logic [LOCAL_LABEL_ADDR_WIDTH-1:0] R_imm_addr_x;
logic R_energy_valid;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        R_ALU_decision <= 1'b0;
        R_address_mode <= ADDR_MODE_NONE;
        R_finish_mode <= FINISH_MODE_NONE;
        R_imm_addr_x <= 'h0;
        R_energy_valid <= 1'b0;
    end
    else if (stall) begin
        R_ALU_decision <= R_ALU_decision;
        R_address_mode <= R_address_mode;
        R_finish_mode <= R_finish_mode;
        R_imm_addr_x <= R_imm_addr_x;
        R_energy_valid <= R_energy_valid;
    end
    else begin
        R_ALU_decision <= O_ALU_decision;
        R_address_mode <= O_address_mode;
        R_finish_mode <= O_finish_mode;
        R_imm_addr_x <= O_imm_addr[LOCAL_LABEL_ADDR_WIDTH-1:0];
        R_energy_valid <= (O_address_mode == ADDR_MODE_DATA) || (op_is_model_out && !op_decision_out) || (O_ftmp_op == FTMP_OP_RELAY);
    end
end

logic [FM_W-1:0] E_finish_mode;
logic [LOCAL_LABEL_ADDR_WIDTH-1:0] E_imm_addr_x;
logic E_act;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        E_finish_mode <= FINISH_MODE_NONE;
        E_imm_addr_x <= 'h0;
        E_act <= 1'b0;
    end
    else if (stall) begin
        E_finish_mode <= E_finish_mode;
        E_imm_addr_x <= E_imm_addr_x;
        E_act <= E_act;
    end
    else begin
        E_finish_mode <= R_finish_mode;
        E_imm_addr_x <= R_imm_addr_x;
        E_act <= R_energy_valid;
    end
end

// fetch stage is directly driven
assign fetch_en_out = (F_address_mode == ADDR_MODE_LABEL) ? 1'b1 : 1'b0;
assign fetch_address_out = F_imm_addr;

assign op_is_read_out = (O_address_mode == ADDR_MODE_DATA) ? 1'b1 : 1'b0;
assign op_read_base_address_out = O_imm_addr;
assign op_is_model_out = (O_ALU_op == ALU_OP_SMOOTH_L || O_ALU_op == ALU_OP_SMOOTH_Q || O_ALU_op == ALU_OP_SMOOTH_P || O_ALU_op == ALU_OP_QUBO) ? 1'b1 : 1'b0;
assign op_model_type_out = (O_ALU_op == ALU_OP_SMOOTH_L) ? 2'b00 :
                        (O_ALU_op == ALU_OP_SMOOTH_Q) ? 2'b01 :
                        (O_ALU_op == ALU_OP_SMOOTH_P) ? 2'b10 : 
                        (O_ALU_op == ALU_OP_QUBO) ? 2'b11 : 2'b00;
assign op_is_regoffset_out = (O_ALU_op == ALU_OP_OFFSET) ? 1'b1 : 1'b0;
assign op_ropr_out = O_ropr;
assign op_decision_out = O_ALU_decision;
assign op_ftmp_and_label_out = (O_ftmp_op == FTMP_OP_AND_LABEL) ? 1'b1 : 1'b0;
assign op_ftmp_and_nlabel_out = (O_ftmp_op == FTMP_OP_AND_NLABEL) ? 1'b1 : 1'b0;
assign op_ftmp_and_curr_label_out = (O_ftmp_op == FTMP_OP_AND_CLABEL) ? 1'b1 : 1'b0;
assign op_ftmp_and_ncurr_label_out = (O_ftmp_op == FTMP_OP_AND_NCLABEL) ? 1'b1 : 1'b0;
assign op_ftmp_relay_out = (O_ftmp_op == FTMP_OP_RELAY) ? 1'b1 : 1'b0;
assign op_load_label_out = O_load_label;
assign op_use_label_reg_out = use_label_reg_hold;
assign op_batch_up_out = (O_finish_mode == FINISH_MODE_BATCH) ? 1'b1 : 1'b0;
assign op_var_clear_out = (O_finish_mode == FINISH_MODE_VARIABLE || O_finish_mode == FINISH_MODE_VARIABLE_LO) ? 1'b1 : 1'b0;

assign read_en_out = (R_address_mode == ADDR_MODE_DATA) ? 1'b1 : 1'b0;
assign read_by_decision_out = R_ALU_decision;

assign energy_accum_finish_out = (E_finish_mode == FINISH_MODE_BATCH || E_finish_mode == FINISH_MODE_VARIABLE || E_finish_mode == FINISH_MODE_VARIABLE_LO || E_finish_mode == FINISH_MODE_GE_ONLY) ? 1'b1 : 1'b0;
assign energy_accum_act_out = E_act;
assign energy_buf_batchfin_out = (E_finish_mode == FINISH_MODE_BATCH || E_finish_mode == FINISH_MODE_GE_ONLY) ? 1'b1 : 1'b0;
assign energy_buf_varfin_out = (E_finish_mode == FINISH_MODE_VARIABLE || E_finish_mode == FINISH_MODE_VARIABLE_LO) ? 1'b1 : 1'b0;
assign energy_buf_varfinbutlack_out = (E_finish_mode == FINISH_MODE_VARIABLE_LO) ? 1'b1 : 1'b0;
assign energy_buf_vid_out = E_imm_addr_x;
assign energy_buf_phase_end_out = (E_finish_mode == FINISH_MODE_PHASE_END) ? 1'b1 : 1'b0;


// wait = valid & !ready. "Valid is set" also means "buffer is busy".
logic valid_reg; 
assign hs_valid = valid_reg && !stall_fetch_notgrant;
assign hs_valid2 = (E_finish_mode == FINISH_MODE_GE_ONLY) && !stall_fetch_notgrant;
// NOTE: if conditon is !stall, there will be circular combinational loop
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        valid_reg <= 1'b0;
    end
    else if (stall) begin
        valid_reg <= valid_reg;
    end
    else if (E_finish_mode == FINISH_MODE_BATCH || E_finish_mode == FINISH_MODE_VARIABLE || E_finish_mode == FINISH_MODE_VARIABLE_LO) begin
        valid_reg <= 1'b1;
    end
    else if (hs_ready && valid_reg) begin
        valid_reg <= 1'b0; // may become slow.
    end
end

logic hs_valid_lackone_syncreg;
assign hs_valid_lackone = hs_valid_lackone_syncreg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        hs_valid_lackone_syncreg <= 1'b0;
    end
    else if (stall) begin
        hs_valid_lackone_syncreg <= hs_valid_lackone_syncreg;
    end
    else if (energy_buf_varfinbutlack_out)
        hs_valid_lackone_syncreg <= 1'b1;
    else if (hs_ready && hs_valid_lackone_syncreg) begin
        hs_valid_lackone_syncreg <= 1'b0; // may become slow.
    end
end


assign stall_buffer_valid = hs_valid && !hs_ready && (E_finish_mode == FINISH_MODE_BATCH || E_finish_mode == FINISH_MODE_VARIABLE || E_finish_mode == FINISH_MODE_VARIABLE_LO);

assign stall_fetch_notgrant = fetch_notgrant_in;

endmodule
