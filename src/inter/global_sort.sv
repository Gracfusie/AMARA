//--------------------------- global_sort ---------------------------//
// author   : Zhan Chen
// date     : 2025-8-6
// lastEdit : 2025-11-6
// describe : the content of packet: the sample value, and target address.

// The DDT memory and the label memory has same address index. (It's also mult-to-mult access. We use the same grant signal)

// originally, this unit aligns with 4x-group (size of one dep_group, 1/4 size of one sampler). Now, it should have the same parallelism as sampler (i.e. U), and fifo buffer is put inside the "sort" unit.

module global_sort #(
    parameter U = 4, // CONSUMER_NUM
    parameter LLMEM_ADDRW = 10,
    parameter MIDX_W = 8,
    parameter GLMEM_ADDRW = 10
    // parameter SM = 8,  // PRODUCER_NUM / Sub Mem Num, keep identical to label_mem_crossbar 
    // parameter SM_ADDR_W = LLMEM_ADDRW - $clog2(SM)
) (
    input clk,
    input rst,
    input [U-1:0] comb_flag_in, // has the meaning of ~enable

    input logic [U-1:0] sampler_valid_hsi,
    output logic [U-1:0] sort_ready_hso,
    input logic [U-1:0][LLMEM_ADDRW-1:0] local_vid_in,
    input logic [U-1:0][MIDX_W-1:0] sample_result_in,
    input logic [U-1:0] phase_end_in,
    input logic phase_reset_in,

    output logic [U-1:0] local_req_out,
    output logic [U-1:0][LLMEM_ADDRW-1:0] local_addr_out,
    output logic [U-1:0][MIDX_W-1:0] local_data_out,
    input logic [U-1:0] local_grant_in,
    input logic [U-1:0][GLMEM_ADDRW:0] dtt_data_in,

    // global_req_out is enabled => indicates that sample is not finished.
    output logic [U-1:0] global_req_out,
    output logic [U-1:0][GLMEM_ADDRW-1:0] global_addr_out,
    output logic [U-1:0][MIDX_W-1:0] global_data_out,
    input logic [U-1:0] global_grant_in,

    output logic phase_finish
);

//--------------------------- interface to llmem---------------------------//
// A DTT result may arrive on every accepted owner write. Reserve room for
// it before granting that write; otherwise a blocked global packet is overwritten.
logic [U-1:0] G_valid;
logic [U-1:0] global_slot_ready;
assign global_slot_ready = ~G_valid | global_grant_in;
assign local_req_out = sampler_valid_hsi & global_slot_ready;
assign local_addr_out = local_vid_in;
assign local_data_out = sample_result_in;
assign sort_ready_hso = local_grant_in & local_req_out;

//--------------------------- Reg DTT Result ---------------------------//
// only read, only given grant.

logic [U-1:0] PG_valid;
always_comb begin
    for (int i = 0; i < U; i++) begin
        PG_valid[i] = local_req_out[i] && local_grant_in[i] && dtt_data_in[i][GLMEM_ADDRW];
    end
end

logic [U-1:0][GLMEM_ADDRW-1:0] G_addr;
logic [U-1:0][MIDX_W-1:0] G_data;

genvar gi;
generate
    for (gi = 0; gi < U; gi++) begin : global_sort_buf
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin
                G_valid[gi] <= 1'b0;
                G_addr[gi] <= 'h0;
                G_data[gi] <= 'h0;
            end
            else if (PG_valid[gi]) begin
                G_valid[gi] <= 1'b1;
                G_addr[gi] <= dtt_data_in[gi][GLMEM_ADDRW-1:0];
                G_data[gi] <= sample_result_in[gi];
            end
            else begin
                // Hold the packet until its write is accepted; a new packet may
                // replace a granted packet on the same edge.
                G_valid[gi] <= G_valid[gi] && !global_grant_in[gi];
                G_addr[gi] <= G_addr[gi];
                G_data[gi] <= G_data[gi];
            end
        end
    end
endgenerate

//--------------------------- interface to glmem ---------------------------//
assign global_req_out = G_valid;
assign global_addr_out = G_addr;
assign global_data_out = G_data;

//--------------------------- phase_end process ---------------------------//
logic [U-1:0] phase_end_reg;
generate
    for (gi = 0; gi < U; gi++) begin : gen_phase_reg_ctrl
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin
                phase_end_reg[gi] <= 1'b0;
            end
            else if (!phase_end_reg[gi]) begin
                phase_end_reg[gi] <= phase_end_in[gi];
            end
            else if (phase_end_reg[gi]) begin
                phase_end_reg[gi] <= !phase_reset_in;
            end
        end
    end
endgenerate

logic [U-1:0] phase_end;
cross_talk #(
    .N(U),
    .DATA_WIDTH(1)
) inst_cross_talk_phase_end (
    .combine_flag  (comb_flag_in),
    .data_in       (phase_end_reg),
    .data_out      (phase_end)
);

logic [U-1:0] glmem_working;
assign glmem_working = global_req_out & ~global_grant_in;

logic phase_finish_conda;
// Require an empty queue, including a DTT result accepted on this edge.
// This places the phase barrier after every global memory write commits.
assign phase_finish_conda = !(|G_valid) && !(|PG_valid) && !(|sampler_valid_hsi); // drain owner writes too
logic phase_finish_condb;
assign phase_finish_condb = &phase_end;

assign phase_finish = phase_finish_conda & phase_finish_condb;

endmodule
