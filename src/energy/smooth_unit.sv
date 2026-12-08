/* verilator lint_off DECLFILENAME */

`define LABEL_WIDTH 8

`ifndef DFLAG
`define DFLAG

// `define OP_CR 2'b01
// `define DATA 4'b0100
// `define SMOOTH_L 4'b0000
// `define SMOOTH_Q 4'b0001
// `define SMOOTH_P 4'b0010
// `define QUBO 4'b0011

`define SModel_WIDTH 2
`define LinM 2'b00
`define TQuadM 2'b01
`define PottsM 2'b10
`define QUBOM 2'b11
`endif

`define SMOOTH_PROCESS_N 1 // it may be hard to consider (the limitation is memory)
`define SMOOTH_INPUT_WIDTH (`SMOOTH_PROCESS_N * `LABEL_WIDTH)
`define SMOOTH_OUTPUT_WIDTH 16

module LTQM (
    input unsigned [`LABEL_WIDTH-1:0] A,
    input unsigned [`LABEL_WIDTH-1:0] B,
    output logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_L,
    output logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_Q
);

    localparam logic [7:0] square_lut [0:15] = '{
        8'b0000_0000,   // 0
        8'b0000_0001,   // 1
        8'b0000_0100,   // 4
        8'b0000_1001,   // 9
        8'b0001_0000,   // 16
        8'b0001_1001,   // 25
        8'b0010_0100,   // 36
        8'b0011_0001,   // 49
        8'b0100_0000,   // 64
        8'b0101_0001,   // 81
        8'b0110_0100,   // 100
        8'b0111_1001,   // 121
        8'b1001_0000,   // 144
        8'b1010_1001,   // 169
        8'b1100_0100,   // 196
        8'b1110_0001    // 225
    };
    always_comb begin
        cost_out_L = (A > B) ? ({A, 8'b0} - {B, 8'b0}) : ({B, 8'b0} - {A, 8'b0});
        if (|cost_out_L[`LABEL_WIDTH-1:4]) begin
            cost_out_Q = 16'hFFFF;
        end else begin
            cost_out_Q = {square_lut[cost_out_L[`LABEL_WIDTH-5:0]], 8'b0};
        end
    end
endmodule

module PottsM (
    input unsigned [`LABEL_WIDTH-1:0] A,
    input unsigned [`LABEL_WIDTH-1:0] B,
    output logic decision_out,
    output logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out
);
always_comb begin
    cost_out = (A == B) ? 16'h0000 : 16'h0100;
    decision_out = (A == B) ? 1'b0 : 1'b1;
end
endmodule

module QUBOM (
    input A,
    input B,
    output logic decision_out,
    output logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out
);
always_comb begin
    cost_out = (A & B) ? 16'h0100 : 16'h0000;
    decision_out = (A & B) ? 1'b1 : 1'b0;
end
endmodule
    

module smooth_unit (
    input en,
    input en_decision,
    input logic signed [`SMOOTH_INPUT_WIDTH-1:0] n_label_data,
    input logic signed [`LABEL_WIDTH-1:0] c_label_data,
    input logic [`SModel_WIDTH-1:0] model_type,
    output logic decision_out,
    output logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out
    // input smooth_unit_i_type i,
    // output smooth_unit_o_type o
);

    logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_L;
    logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_Q;
    logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_P;
    logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_QUBO;
    
    LTQM ltqm_inst (
        .A(n_label_data),
        .B(c_label_data),
        .cost_out_L(cost_out_L),
        .cost_out_Q(cost_out_Q)
    );

    PottsM potts_inst (
        .A(n_label_data),
        .B(c_label_data),
        .decision_out(decision_out_P),
        .cost_out(cost_out_P)
    );

    QUBOM qubo_inst (
        .A(n_label_data[0]),
        .B(c_label_data[0]),
        .decision_out(decision_out_QUBO),
        .cost_out(cost_out_QUBO)
    );

    logic signed [`SMOOTH_OUTPUT_WIDTH-1:0] cost_out_F;
    always_comb begin
        cost_out_F = 16'h0000;
        if (en && !en_decision) begin
            case (model_type[1:0])
                `LinM: cost_out_F = cost_out_L;
                `TQuadM: cost_out_F = cost_out_Q;
                `PottsM: cost_out_F = cost_out_P;
                `QUBOM: cost_out_F = cost_out_QUBO;
                default: cost_out_F = 16'h0000; // default case
            endcase
        end
    end

    logic decision_out_F;
    always_comb begin
        decision_out_F = 1'b0;
        if (en && en_decision) begin
            case (model_type[1:0])
                `LinM: decision_out_F = 1'b0;
                `TQuadM: decision_out_F = 1'b0;
                `PottsM: decision_out_F = decision_out_P;
                `QUBOM: decision_out_F = decision_out_QUBO;
                default: decision_out_F = 1'b0;
            endcase
        end
    end

    assign decision_out = decision_out_F;
    assign cost_out = cost_out_F;

endmodule
