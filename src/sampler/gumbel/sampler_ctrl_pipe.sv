//--------------------------- sampler_ctrl_pipe ---------------------------//
// author   : Zhan Chen
// date     : 2025-10-31
// lastEdit : 2025-11-6
// describe : Pipeline for control signals in Gumbel Sampler, Fixed Parameter

module sampler_ctrl_pipe #(
    parameter U = 4,
    parameter VID_W = 12,
    parameter MIDX_W = 8
) (
    input clk,
    input rst,
    output logic [U-1:0] stall_out,

    input logic [U-1:0] energy_valid_hsi,
    input logic [U-1:0] gumbel_valid_hsi,
    output logic [U-1:0] sampler_ready_hso,

    /* verilator lint_off UNUSEDSIGNAL */ // comb_flag_in[0]
    input logic [U-1:0] comb_flag_in,
    output logic [3:0] comp_pass_out,
    output logic [3:0] comp_accum_out,
    output logic [1:0] comp1_pass_out,
    output logic [1:0] comp1_accum_out,
    output logic [0:0] comp2_pass_out,
    output logic [0:0] comp2_accum_out,

    input logic [U-1:0] phase_end_in,
    input logic [U-1:0] with_vid_in,
    input logic [U-1:0][VID_W-1:0] vid_in,
    input logic [U-1:0][MIDX_W-1:0] batch_in,

    output logic [3:0] mix_en_out,
    output logic [3:0] comp_firstbatch_out,
    // output logic [3:0] comp_finalbatch_out,
    output logic [3:0] comp_en_out,
    output logic [1:0] comp1_firstbatch_out,
    // output logic [1:0] comp1_finalbatch_out,
    output logic [1:0] comp1_en_out,
    output logic [0:0] comp2_firstbatch_out,
    // output logic [0:0] comp2_finalbatch_out,
    output logic [0:0] comp2_en_out,

    output logic [3:0] en_buffer_out,
    output logic [3:0][VID_W-1:0] buffer_vid,
    output logic [3:0] buffer_phase_end,

    output logic [3:0] buffer_valid_hso,
    input logic [3:0] sort_ready_hsi
);

logic [U-1:0] stall_buffer_valid;
logic [U-1:0] stall;
assign stall = stall_buffer_valid;
assign stall_out = stall;

always_comb begin
    for (int i = 0; i < U; i++) begin
        sampler_ready_hso[i] = energy_valid_hsi[i] && gumbel_valid_hsi[i] && !stall[i];
    end
end

// M stage is combinational stage
// C stage is first register stage
// B stage is following some (C/C1/C2) stage according to comb flag.



// we think the comb_flag_in is stable during sampling process.
always_comb begin
    // if there is no comb flag, only "comp" is enabled and work as accum mode.
    comp_pass_out = 4'b0;
    comp_accum_out = 4'b1111;
    comp1_pass_out = 2'b0;
    comp1_accum_out = 2'b0;
    comp2_pass_out = 1'b0;
    comp2_accum_out = 1'b0;
    // if comb_flag_in[1] / comb_flag_in[3] is 1, then result is from "comp1" level.
    if (comb_flag_in[1]) begin
        comp_pass_out[0] = 1'b1;
        comp_pass_out[1] = 1'b1;
        comp_accum_out[0] = 1'b0;
        comp_accum_out[1] = 1'b0;
        comp1_accum_out[0] = 1'b1;
    end
    if (comb_flag_in[3]) begin
        comp_pass_out[2] = 1'b1;
        comp_pass_out[3] = 1'b1;
        comp_accum_out[2] = 1'b0;
        comp_accum_out[3] = 1'b0;
        comp1_pass_out[1] = 1'b1;
    end
    // if comb_flag_in[2] is 1, then result is form "comp2" level.
    if (comb_flag_in[2]) begin
        comp_pass_out = 4'b1111;
        comp_accum_out = 4'b0;
        comp1_pass_out = 2'b1;
        comp1_accum_out = 2'b0;
        comp2_accum_out = 1'b1;
    end
end

logic [3:0] M_firstbatch;
logic [3:0] M_finalbatch;
logic [3:0] M_phase_end;
always_comb begin
    for (int i = 0; i < 4; i++) begin
        M_firstbatch[i] = (|batch_in[i]) ? 1'b0: 1'b1;
        M_finalbatch[i] = (with_vid_in[i]) ? 1'b1: 1'b0;
        M_phase_end[i] = (phase_end_in[i]) ? 1'b1: 1'b0;
    end
end

logic [3:0] M_en; assign mix_en_out = M_en;
always_comb begin
    for (int i = 0; i < 4; i++) begin
        M_en[i] = energy_valid_hsi[i] && gumbel_valid_hsi[i] && !stall[i];
    end
end

//--------------------------- pipeline ctrl reg ---------------------------//

logic [3:0] C_firstbatch; assign comp_firstbatch_out = C_firstbatch;
logic [3:0] C_finalbatch; //assign comp_finalbatch_out = C_finalbatch;
logic [3:0] C_en; assign comp_en_out = C_en;
logic [3:0] C_phase_end;
logic [3:0][VID_W-1:0] C_vid;

genvar gi;
generate
    for (gi = 0; gi < 4; gi = gi + 1) begin : gen_C_stage
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin
                C_firstbatch[gi] <= 1'b0;
                C_finalbatch[gi] <= 1'b0;
                C_en[gi] <= 1'b0;
                C_phase_end[gi] <= 1'b0;
                C_vid[gi] <= 'h0;
            end
            else if (stall[gi]) begin
                C_firstbatch[gi] <= C_firstbatch[gi];
                C_finalbatch[gi] <= C_finalbatch[gi];
                C_en[gi] <= C_en[gi];
                // Keep a phase-end pulse that arrives while the output lane is stalled.
                C_phase_end[gi] <= C_phase_end[gi] | M_phase_end[gi];
                C_vid[gi] <= C_vid[gi];
            end
            else begin
                C_firstbatch[gi] <= M_firstbatch[gi];
                C_finalbatch[gi] <= M_finalbatch[gi];
                C_en[gi] <= M_en[gi];
                C_phase_end[gi] <= M_phase_end[gi];
                C_vid[gi] <= vid_in[gi];
            end
        end
    end
endgenerate


logic [1:0] C1_firstbatch; assign comp1_firstbatch_out = C1_firstbatch;
logic [1:0] C1_finalbatch; //assign comp1_finalbatch_out = C1_finalbatch;
logic [1:0] C1_en; assign comp1_en_out = C1_en;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        C1_firstbatch[0] <= 1'b0;
        C1_finalbatch[0] <= 1'b0;
        C1_en[0] <= 1'b0;
    end
    else if (stall[0]) begin
        C1_firstbatch[0] <= C1_firstbatch[0];
        C1_finalbatch[0] <= C1_finalbatch[0];
        C1_en[0] <= C1_en[0];
    end
    else if (comp1_pass_out[0] || comp1_accum_out[0]) begin
        C1_firstbatch[0] <= C_firstbatch[0];
        C1_finalbatch[0] <= C_finalbatch[0];
        C1_en[0] <= C_en[0];
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        C1_firstbatch[1] <= 1'b0;
        C1_finalbatch[1] <= 1'b0;
        C1_en[1] <= 1'b0;
    end
    else if (stall[2]) begin
        C1_firstbatch[1] <= C1_firstbatch[1];
        C1_finalbatch[1] <= C1_finalbatch[1];
        C1_en[1] <= C1_en[1];
    end
    else if (comp1_pass_out[1] || comp1_accum_out[1]) begin
        C1_firstbatch[1] <= C_firstbatch[2];
        C1_finalbatch[1] <= C_finalbatch[2];
        C1_en[1] <= C_en[2];
    end
end

logic [0:0] C2_firstbatch; assign comp2_firstbatch_out = C2_firstbatch;
logic [0:0] C2_finalbatch; //assign comp2_finalbatch_out = C2_finalbatch;
logic [0:0] C2_en; assign comp2_en_out = C2_en;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        C2_firstbatch <= 1'b0;
        C2_finalbatch <= 1'b0;
        C2_en <= 1'b0;
    end
    else if (stall[0]) begin
        C2_firstbatch <= C2_firstbatch;
        C2_finalbatch <= C2_finalbatch;
        C2_en <= C2_en;
    end
    else if (comp2_pass_out[0] || comp2_accum_out[0]) begin
        C2_firstbatch[0] <= C1_firstbatch[0];
        C2_finalbatch[0] <= C1_finalbatch[0];
        C2_en[0] <= C1_en[0];
    end
end

logic [3:0] PB_en_wire;
logic [3:0] PB_en;              assign en_buffer_out = PB_en;
logic [3:0][VID_W-1:0] B_vid;   assign buffer_vid = B_vid;
logic [3:0] B_phase_end;        assign buffer_phase_end = B_phase_end;

always_comb begin
    PB_en_wire = C_en & C_finalbatch;
    if (comb_flag_in[2]) begin
        PB_en_wire[0] = C2_en[0] & C2_finalbatch[0];
    end
    else if (comb_flag_in[1] || comb_flag_in[3]) begin
        if (comb_flag_in[1]) begin
            PB_en_wire[0] = C1_en[0] & C1_finalbatch[0];
            PB_en_wire[1] = 1'b0;
        end
        if (comb_flag_in[3]) begin
            PB_en_wire[2] = C1_en[1] & C1_finalbatch[1];
            PB_en_wire[3] = 1'b0;
        end
    end
end

generate
    for (gi = 0; gi < 4; gi++) begin : gen_PB_en
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin 
                PB_en[gi] <= 1'b0; end
            else if (stall[gi]) begin
                PB_en[gi] <= PB_en[gi];
            end
            else begin
                PB_en[gi] <= PB_en_wire[gi];
            end
        end
    end
endgenerate

logic [3:0][VID_W-1:0] C1_vid;
logic [1:0][VID_W-1:0] C2_vid;
logic [0:0][VID_W-1:0] C3_vid;

generate
    for (gi = 0; gi < 4; gi = gi + 1) begin : gen_C1_vid
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin 
                C1_vid[gi] <= 'h0; end
            else if (stall[gi]) begin 
                C1_vid[gi] <= C1_vid[gi]; end
            else begin 
                C1_vid[gi] <= C_vid[gi]; end
        end
    end
    for (gi = 0; gi < 2; gi = gi + 1) begin : gen_C2_vid
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin 
                C2_vid[gi] <= 'h0; end
            else if (stall[gi*2]) begin 
                C2_vid[gi] <= C2_vid[gi]; end
            else begin 
                C2_vid[gi] <= C1_vid[gi*2]; end
        end
    end
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin 
            C3_vid[0] <= 'h0; end
        else if (stall[0]) begin 
            C3_vid[0] <= C3_vid[0]; end
        else begin 
            C3_vid[0] <= C2_vid[0]; end
    end
endgenerate

logic [3:0] C1_phase_end;
logic [1:0] C2_phase_end;
logic [0:0] C3_phase_end;

generate
    for (gi = 0; gi < 4; gi = gi + 1) begin : gen_C1_phase_end
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin 
                C1_phase_end[gi] <= 1'b0; end
            else if (stall[gi]) begin 
                C1_phase_end[gi] <= C1_phase_end[gi]; end
            else begin 
                C1_phase_end[gi] <= C_phase_end[gi]; end
        end
    end
    for (gi = 0; gi < 2; gi = gi + 1) begin : gen_C2_phase_end
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin 
                C2_phase_end[gi] <= 1'b0; end
            else if (stall[gi*2]) begin 
                C2_phase_end[gi] <= C2_phase_end[gi]; end
            else begin 
                C2_phase_end[gi] <= C1_phase_end[gi*2]; end
        end
    end
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin 
            C3_phase_end[0] <= 1'b0; end
        else if (stall[0]) begin 
            C3_phase_end[0] <= C3_phase_end[0]; end
        else begin 
            C3_phase_end[0] <= C2_phase_end[0]; end
    end
endgenerate

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        B_phase_end[0] <= 1'b0; end
    else if (stall[0]) begin
        B_phase_end[0] <= B_phase_end[0]; end
    else begin
        if (comb_flag_in[2]) begin
            B_phase_end[0] <= C3_phase_end[0]; end
        else if (comb_flag_in[1]) begin
            B_phase_end[0] <= C2_phase_end[0]; end
        else begin
            B_phase_end[0] <= C1_phase_end[0]; end
    end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        B_phase_end[1] <= 1'b0; end
    else if (stall[1]) begin
        B_phase_end[1] <= B_phase_end[1]; end
    else begin
        B_phase_end[1] <= C1_phase_end[1]; end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        B_phase_end[2] <= 1'b0; end
    else if (stall[2]) begin
        B_phase_end[2] <= B_phase_end[2]; end
    else begin
        if (comb_flag_in[3]) begin
            B_phase_end[2] <= C2_phase_end[1]; end
        else begin
            B_phase_end[2] <= C1_phase_end[2]; end
    end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        B_phase_end[3] <= 1'b0; end
    else if (stall[3]) begin
        B_phase_end[3] <= B_phase_end[3]; end
    else begin
        B_phase_end[3] <= C1_phase_end[3]; end
end

// Write B_vid.
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin 
        B_vid[0] <= 'h0; end
    else if (stall[0]) begin 
        B_vid[0] <= B_vid[0]; end
    else if (PB_en[0])  begin
        if (comb_flag_in[2]) begin
            B_vid[0] <= C3_vid[0]; end
        else if (comb_flag_in[1]) begin
            B_vid[0] <= C2_vid[0]; end
        else begin 
            B_vid[0] <= C1_vid[0]; end
    end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin 
        B_vid[1] <= 'h0; end
    else if (stall[1]) begin 
        B_vid[1] <= B_vid[1]; end
    else if (PB_en[1]) begin 
        B_vid[1] <= C1_vid[1]; end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin 
        B_vid[2] <= 'h0; end
    else if (stall[2]) begin 
        B_vid[2] <= B_vid[2]; end
    else if (PB_en[2])  begin
        if (comb_flag_in[3]) begin
            B_vid[2] <= C2_vid[1]; end
        else begin 
            B_vid[2] <= C1_vid[2]; end
    end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin 
        B_vid[3] <= 'h0; end
    else if (stall[3]) begin 
        B_vid[3] <= B_vid[3]; end
    else if (PB_en[3]) begin 
        B_vid[3] <= C1_vid[3]; end
end

//--------------------------- handshake and stall ---------------------------//
// adopt same logic as in ctrl_pipeline (energy units)
logic [3:0] valid_reg; assign buffer_valid_hso = valid_reg;
generate
    for (gi = 0; gi < 4; gi = gi + 1) begin : gen_valid_logic
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin
                valid_reg[gi] <= 1'b0;
            end
            else if (stall[gi]) begin
                valid_reg[gi] <= valid_reg[gi];
            end
            else if (PB_en[gi]) begin
                valid_reg[gi] <= 1'b1;
            end
            else if (sort_ready_hsi[gi] && valid_reg[gi]) begin
                valid_reg[gi] <= 1'b0;
            end
        end
        assign stall_buffer_valid[gi] = buffer_valid_hso[gi] && !sort_ready_hsi[gi] && PB_en[gi];
    end
endgenerate


endmodule
