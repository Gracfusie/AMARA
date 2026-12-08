//--------------------------- energy scheduler ---------------------------//
// author   : Zhan Chen
// date     : 2025-7-29
// lastEdit : 2025-11-6
// describe : The input signal stimulator for the energy generation unit (dep_group).

// parameter info: an energy schedule can manage 16 energy units (1 variable with 16 or more labels, 2 variables with 8 labels, 3 variables with 8,4,4 labels, 4 variables with 4 labels)

// macro definition: INSTR_WIDTH

module energy_scheduler #(
    parameter U = 4,
    parameter IROM_ADDR_W = 14,
    parameter IROM_DATA_W = 20,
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
    input logic [U-1:0] comb_flag_in,
    input logic pc_clear_in,
    input logic phase_change_flag_in,
    input logic [U-1:0][0:0] instr_supply_stall_inback,

    output logic [U-1:0][`INSTR_WIDTH-1:0] instruction_out,
    output logic [U-1:0][0:0] instr_valid_out
`ifdef FPGA_WORKFLOW
    ,
    input logic [U-1:0] ext_irom_read_en,
    input logic [U-1:0] ext_irom_write_en,
    input logic [U-1:0][IROM_ADDR_W-1:0] ext_irom_addr,
    input logic [U-1:0][IROM_DATA_W-1:0] ext_irom_wdata,
    output logic [U-1:0][IROM_DATA_W-1:0] ext_irom_rdata,
    output logic [U-1:0] ext_irom_rvalid
`endif
);


genvar gi;

//--------------------------- x4 pc ---------------------------//

logic [U-1:0][IROM_ADDR_W-1:0] program_counter;
logic [U-1:0] pc_incre_enable;
logic [U-1:0] instr_ensupply;
logic [U-1:0] pc_phase_end_stall; // is wire

always_comb begin
    for (int i = 0; i < U; i++) begin
        pc_incre_enable[i] = !instr_supply_stall_inback[i] && !pc_phase_end_stall[i] && !comb_flag_in[i];
        instr_ensupply[i] = !pc_phase_end_stall[i] && !comb_flag_in[i];
    end
end

generate
    for (gi = 0; gi < U; gi++) begin : gen_pc_logic
        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin
                program_counter[gi] <= 'h0;
            end
            else if (pc_clear_in) begin
                program_counter[gi] <= 'h0;
            end
            else if (pc_incre_enable[gi]) begin
                program_counter[gi] <= program_counter[gi] + 1;
            end
            else begin
                program_counter[gi] <= program_counter[gi];
            end
        end
    end
endgenerate


//--------------------------- instruction memory ---------------------------//
logic [U-1:0][IROM_ADDR_W-1:0]  instrmem_addr;
logic [U-1:0]                   instrmem_en;
logic [U-1:0][IROM_DATA_W-1:0]  instrmem_rdata;

`ifdef FPGA_WORKFLOW
    generate
        for (gi = 0; gi < U; gi++) begin : sub_instr_mem_bram
            fpga_sp_bram #(
                .ADDR_WIDTH(IROM_ADDR_W),
                .DATA_WIDTH(IROM_DATA_W),
                .USE_CLK2X(BRAM_USE_CLK2X)
            ) inst_instr_bram (
                .clk    (clk),
                .clk_2x (clk_2x),
                .rst    (rst),
                .addr   (instrmem_addr[gi]),
                .en     (instrmem_en[gi]),
                .we     (ext_irom_write_en[gi]),
                .din    (ext_irom_wdata[gi]),
                .dout   (instrmem_rdata[gi])
            );
        end
    endgenerate
`elsif AMARA_ASIC
    for (genvar gi=0; gi<U; gi++) begin : gen_asic_memory
        amara_image_sram #(.AW(IROM_ADDR_W), .DW(IROM_DATA_W)) mem (
            .clk(clk), .rst(rst), .en(instrmem_en[gi]), .addr(instrmem_addr[gi]), .data(instrmem_rdata[gi]),
            .load_en((mem_load[74] && mem_load[73:70] == 4'd2 && mem_load[59:54] == gi)), .load_addr(mem_load[53:38]), .load_data(mem_load[37:0]));
    end
`elsif SYNTHESIS
    always_comb begin
        instrmem_rdata <= 'h0;
    end
`else
    generate
        for (gi = 0; gi < U; gi++) begin : sub_instr_mem
            ram_model #(
                .ADDR_WIDTH(IROM_ADDR_W),
                .T(logic [IROM_DATA_W-1:0]),
                .INIT_FILE(
                    $sformatf("%sinstrmem_block%0d_unit%0d.hex", INIT_FILE_PREFIX, idB, gi)
                )
            ) inst_instr_mem (
                .clk(clk),
                .rst(rst),
                .addr(instrmem_addr[gi]),
                .en(instrmem_en[gi]),
                .we(1'b0),
                .din({IROM_DATA_W{1'b0}}), // TODO: support write-in of instruction memory
                .dout(instrmem_rdata[gi])
            );
        end
    endgenerate
`endif

always_comb begin
    for (int i = 0; i < U; i++) begin
`ifdef FPGA_WORKFLOW
        if (ext_irom_read_en[i] || ext_irom_write_en[i]) begin
            instrmem_addr[i] = ext_irom_addr[i];
            instrmem_en[i] = 1'b1;
        end
        else begin
            instrmem_addr[i] = program_counter[i];
            instrmem_en[i] = pc_incre_enable[i];
        end
`else
        instrmem_addr[i] = program_counter[i];
        instrmem_en[i] = pc_incre_enable[i];
`endif
    end
end

`ifdef FPGA_WORKFLOW
logic [U-1:0] ext_irom_read_en_d;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        ext_irom_read_en_d <= '0;
        ext_irom_rvalid <= '0;
    end
    else begin
        ext_irom_read_en_d <= ext_irom_read_en & ~ext_irom_write_en;
        ext_irom_rvalid <= ext_irom_read_en_d;
    end
end

always_comb begin
    ext_irom_rdata = instrmem_rdata;
end
`endif

cross_talk #(
    .N(U),
    .DATA_WIDTH(IROM_DATA_W)
) inst_cross (
    .combine_flag (comb_flag_in),
    .data_in      (instrmem_rdata),
    .data_out     (instruction_out)
);

logic [U-1:0] instr_ensupply_delay;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        instr_ensupply_delay <= 'h0;
    end
    else begin
        for (int i = 0; i < U; i++) begin
            // The ROM output is held during backpressure. Keep its valid bit
            // until the execution pipeline accepts the instruction as well.
            if (!instr_supply_stall_inback[i]) begin
                instr_ensupply_delay[i] <= instr_ensupply[i];
            end
        end
    end
end

always_comb begin
    for (int i = 0; i < U; i++) begin
        instr_valid_out[i] = instr_ensupply_delay[i];
    end
end

//--------------------------- check phase_end signal ---------------------------//
// Mealy Machine style
logic [U-1:0] check_phase_end_wire;
logic [U-1:0] state_phase_end;
assign pc_phase_end_stall = state_phase_end | check_phase_end_wire;

generate
    for (gi = 0; gi < U; gi++) begin : gen_phase_end
        always_comb begin
            check_phase_end_wire[gi] = 1'b0;
            if (instr_valid_out[gi]) begin
                if (instruction_out[gi][`ID_OP_H:`ID_OP_L] == `OP_CTRL) begin
                    if (instruction_out[gi][`ID_IM_FUNC_H:`ID_IM_FUNC_L] == `FUNC_CTRL_PHASE_END) begin
                        check_phase_end_wire[gi] = 1'b1;
                    end
                end
            end
        end

        always_ff @(posedge clk or posedge rst) begin
            if (rst) begin
                state_phase_end[gi] <= 1'b0;
            end
            else if (!state_phase_end[gi]) begin
                state_phase_end[gi] <= check_phase_end_wire[gi] && !instr_supply_stall_inback[gi];
            end
            else if (state_phase_end[gi]) begin
                if (phase_change_flag_in) begin
                    state_phase_end[gi] <= 1'b0;
                end
                else begin
                    state_phase_end[gi] <= state_phase_end[gi];
                end
            end
        end
    end
endgenerate


endmodule
