//--------------------------- fetch_mem_c ---------------------------//
// author   : Zhan Chen
// create   : 2025-7-16
// lastEdit : 2025-11-6
// describe : Fetch Memory (Central)

// History Notes
// a submodule of energy units (stage 1/4), replace the fuction of fetch_mem because the control unit should not be separated because we use SIMD.
// NOTE: we have moved "data memory read" to stage 3/4, so this module only controls the reading of label memory (local and global).

// NOTE: the data will not be transferred to the next stage until access_valid is returned from memory controller. access_valid means the data is ready next cycle.


module fetch_mem_c #(
    parameter LABEL_ADDR_WIDTH = 12,
    parameter GLOBAL_ADDR_WIDTH = LABEL_ADDR_WIDTH,
    parameter LABEL_WIDTH = 8
) (
    input clk,
    input rst,
    input logic stall,
    output logic fetch_notgrant_outctrl,
//--------------------------- instr_ctrl ---------------------------//
    // input logic [`INSTR_WIDTH-1:0] instruction_inpipe,
    // input logic [LOCAL_VID_WIDTH-1:0] local_vid_inpipe,
    // input logic instr_valid_inpipe,
    // input logic last_instr_inpipe,
    // output logic [`INSTR_WIDTH-1:0] instruction_outpipe, // TODO: stop giving instruction to the next stage to save working registers.
    // output logic [LOCAL_VID_WIDTH-1:0] local_vid_outpipe,
    // output logic instr_valid_outpipe,
    // output logic last_instr_outpipe,
    input logic en_in,
    input logic [GLOBAL_ADDR_WIDTH:0] address_in,

`ifdef NEW_LMEM
    input logic [15:0] phase_in,
    input logic round_state_in,

    input logic write_grant_label_outmem,
    output logic enwrite_label_outmem,
    output logic [LABEL_ADDR_WIDTH-1:0] write_laddr_outmem,
    output logic [37:0] write_label_outmem,
`endif

//--------------------------- mem---------------------------//
    input logic access_valid_label_inmem,
    input logic access_valid_global_label_inmem,
    output logic enread_label_outmem,
    output logic enread_global_label_outmem,
    output logic [LABEL_ADDR_WIDTH-1:0] read_laddr_outmem,
    output logic [GLOBAL_ADDR_WIDTH-1:0] read_gaddr_outmem,

`ifdef NEW_LMEM
    input logic unsigned [37:0] dllmem_inmem,
`else
    input logic unsigned [LABEL_WIDTH-1:0] dllmem_inmem,
`endif
    input logic unsigned [LABEL_WIDTH-1:0] dglmem_inmem,
    
//--------------------------- fetch from ---------------------------//
    output logic unsigned [LABEL_WIDTH-1:0] d_out
);

`ifdef FIRST_READ_MC
// state_field denotes the cached owner's version, not a consumer round flag.
logic waiting;
logic needs_refresh, expected_version;
logic [GLOBAL_ADDR_WIDTH-1:0] held_gid, replica_gid;
generate
    if (GLOBAL_ADDR_WIDTH > LABEL_ADDR_WIDTH) begin : gen_wide_gid
        assign replica_gid = {address_in[GLOBAL_ADDR_WIDTH], dllmem_inmem[12:1]};
    end else begin : gen_narrow_gid
        assign replica_gid = dllmem_inmem[12:1];
    end
endgenerate
assign expected_version=round_state_in ^ (phase_in>dllmem_inmem[28:13]);
assign needs_refresh=en_in && access_valid_label_inmem && dllmem_inmem[29] &&
    (dllmem_inmem[0]!=expected_version);
assign fetch_notgrant_outctrl=en_in && (!access_valid_label_inmem || needs_refresh);
assign enread_label_outmem=en_in; // Resume as soon as committed SRAM is fresh.
assign read_laddr_outmem=address_in[LABEL_ADDR_WIDTH-1:0];
assign enread_global_label_outmem=1'b0;
assign read_gaddr_outmem=access_valid_label_inmem ? replica_gid : held_gid;
// Only the shared block RX writer commits a multicast replica.
assign enwrite_label_outmem=1'b0;
assign write_laddr_outmem='0;
assign write_label_outmem='0;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin waiting<=0; held_gid<='0; d_out<='0; end
    else begin
        if (!waiting && needs_refresh) begin waiting<=1; held_gid<=replica_gid; end
        else if (waiting && access_valid_label_inmem && !needs_refresh) waiting<=0;
        if (!stall && access_valid_label_inmem && !needs_refresh)
            d_out<=dllmem_inmem[37:30];
    end
end
`ifndef SYNTHESIS
always @(posedge clk) if(!rst && needs_refresh)
    $fatal(1,"GL-less operand was not broadcast before its use");
`endif
`else
`ifdef NEW_LMEM
logic [1:0] state;
logic cond_update_decision;
logic is_global;
logic is_wb;
logic not_grant;
logic ll_not_grant;
logic [37:0] stashed_dllmem;
logic [LABEL_ADDR_WIDTH-1:0] stashed_laddr;
logic [LABEL_ADDR_WIDTH-1:0] stashed_gaddr;
assign fetch_notgrant_outctrl = not_grant || ll_not_grant;
`else 
logic access_valid;
assign access_valid = access_valid_label_inmem || access_valid_global_label_inmem;
assign fetch_notgrant_outctrl = (enread_label_outmem || enread_global_label_outmem) && !access_valid;
`endif

//--------------------------- mem_ctrl_assignment ---------------------------//

`ifdef NEW_LMEM
// 1. by default, fetch from the local label memory. local label memory has a extra field telling whether the label should be pulled from the global label memory.
// 2. if the judge is global, give stall and fetch from the global label memory.

parameter STATE_NONE = 2'b00;
// parameter STATE_GET_DTT = 2'b01;
parameter STATE_GET_GL = 2'b01;
parameter STATE_WB = 2'b10;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        state <= STATE_NONE;
    end
    else if (en_in) begin
        if (state == STATE_NONE) begin
            if (cond_update_decision) begin
                state <= STATE_GET_GL;
            end
        end
        else if (state == STATE_GET_GL) begin
            if (access_valid_global_label_inmem) begin
                if (write_grant_label_outmem) begin
                    state <= STATE_NONE;
                end
                else begin
                    state <= STATE_WB;
                end
            end
        end
        else if (state == STATE_WB) begin
            if (write_grant_label_outmem) begin
                state <= STATE_NONE;
            end
        end
    end
end


assign is_global = (state==STATE_GET_GL);
assign is_wb = (state==STATE_GET_GL && access_valid_global_label_inmem) || state==STATE_WB;
assign not_grant = (state==STATE_NONE && cond_update_decision) || (state==STATE_GET_GL && !access_valid_global_label_inmem) || (state==STATE_GET_GL && access_valid_global_label_inmem && !write_grant_label_outmem) || (state==STATE_WB && !write_grant_label_outmem);
assign ll_not_grant = (state==STATE_NONE && en_in && !access_valid_label_inmem);

always_comb begin
    enread_label_outmem = 1'b0;
    enread_global_label_outmem = 1'b0;
    read_laddr_outmem = 'h000;
    read_gaddr_outmem = 'h000;

    if (en_in) begin
        if (is_global) begin
            enread_global_label_outmem = 1'b1;
            // Local VID and GLMEM address differ for replicated entries.
            // The local read is no longer active in STATE_GET_GL, therefore
            // use the DTT address captured with the initial local read.
            read_gaddr_outmem = stashed_gaddr;
        end
        else if (state == STATE_NONE) begin
            enread_label_outmem = 1'b1;
            read_laddr_outmem = address_in[LABEL_ADDR_WIDTH-1:0];
        end
    end
end

// 新的llmem字段是：label(8)+is_global(1)+phase(16)+dtt(12)

logic [7:0] label_field;
logic is_global_field;
logic [15:0] phase_field;
logic [11:0] dtt_field;
logic state_field;
always_comb begin
    label_field = dllmem_inmem[37:30];
    is_global_field = dllmem_inmem[29];
    phase_field = dllmem_inmem[28:13];
    dtt_field = dllmem_inmem[12:1];
    state_field = dllmem_inmem[0];
end
always_comb begin
    cond_update_decision = 0;
    if (state == STATE_NONE) begin
        if (access_valid_label_inmem) begin
            if (is_global_field) begin
                if (phase_field == phase_in) begin
                    if (state_field == round_state_in) begin
                        cond_update_decision = 1;
                    end
                end
            end
        end
    end
end
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        stashed_dllmem <= 'h0;
        stashed_laddr <= 'h0;
        stashed_gaddr <= 'h0;
    end
    else if (state == STATE_NONE && en_in && access_valid_label_inmem) begin
        stashed_dllmem <= dllmem_inmem;
        stashed_laddr <= address_in[LABEL_ADDR_WIDTH-1:0];
        stashed_gaddr <= dtt_field;
    end
end


logic [7:0] stashed_update_label;
logic [7:0] update_label;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        stashed_update_label <= 'h00;
    end
    else if (state==STATE_GET_GL && access_valid_global_label_inmem) begin
        stashed_update_label <= dglmem_inmem;
    end
end
assign update_label = (state == STATE_WB) ? stashed_update_label : dglmem_inmem;

always_comb begin
    enwrite_label_outmem = is_wb || (state==STATE_GET_GL && access_valid_global_label_inmem);
    write_laddr_outmem = stashed_laddr;
    write_label_outmem = {update_label, stashed_dllmem[29], stashed_dllmem[28:13], stashed_dllmem[12:1], ~round_state_in};
end

`else
always_comb begin
    // enread_data_outmem = 1'b0;
    enread_label_outmem = 1'b0;
    enread_global_label_outmem = 1'b0;
    read_laddr_outmem = 'h000;
    read_gaddr_outmem = 'h000;

    if (en_in) begin
        if (address_in[GLOBAL_ADDR_WIDTH] == 1'b1) begin // Global
            enread_global_label_outmem = 1'b1;
            read_gaddr_outmem = address_in[GLOBAL_ADDR_WIDTH-1:0];
        end
        else if (address_in[GLOBAL_ADDR_WIDTH] == 1'b0) begin // Local
            enread_label_outmem = 1'b1;
            read_laddr_outmem = address_in[LABEL_ADDR_WIDTH-1:0];
        end
    end
end
`endif

`ifdef NEED_DELAY
    //--------------------------- mem_info_register_ctrl ---------------------------//

    logic [1:0] mem_info_reg; // TODO: Reduce to 1 bit if data memory read is removed.
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            mem_info_reg <= 2'h0;
        end
        else if (stall) begin
            mem_info_reg <= mem_info_reg;
        end
        else if (access_valid) begin
            // if (enread_data_outmem) begin
            //     mem_info_reg <= 2'b10;
            // end
            if (enread_label_outmem) begin
                mem_info_reg <= 2'b01;
            end
            else if (enread_global_label_outmem) begin
                mem_info_reg <= 2'b11;
            end
            else begin
                mem_info_reg <= 2'b00;
            end
        end
    end
    // assign mem_info_outctrl = mem_info_reg;

    //--------------------------- datapath (label memory read) ---------------------------//
    always_comb begin
        d_out = 'h00;
        if (mem_info_reg == 2'b01) begin
            d_out = dllmem_inmem;
        end
        else if (mem_info_reg == 2'b11) begin
            d_out = dglmem_inmem;
        end
    end

`elsif NEW_LMEM
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            d_out <= 'h00;
        end
        else if (stall) begin
            d_out <= d_out;
        end
        else if (enwrite_label_outmem) begin
            d_out <= update_label;
        end
        // While waiting for GLMEM, the LLMEM output still carries the stale
        // replica.  Only consume an ordinary LLMEM response in STATE_NONE.
        else if (state == STATE_NONE && access_valid_label_inmem && !cond_update_decision) begin
            d_out <= label_field;
        end
    end
`else

    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            d_out <= 'h00;
        end
        else if (stall) begin
            d_out <= d_out;
        end
        else if (enread_label_outmem) begin
            d_out <= dllmem_inmem;
        end
        else if (enread_global_label_outmem) begin
            d_out <= dglmem_inmem;
        end
    end    

`endif

`endif

endmodule
