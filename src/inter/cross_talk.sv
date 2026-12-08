/* verilator lint_off DECLFILENAME */

// divergence, input can be null but output is always full.
module cross_talk #(
    parameter N = 4,
    parameter DATA_WIDTH = 16
) (
    // combine_flag[0] is never used, because there's no 'previous' data for data[0] to combine with.
    /* verilator lint_off UNUSEDSIGNAL */
    input logic [N-1:0] combine_flag,
    input logic [N-1:0][DATA_WIDTH-1:0] data_in,
    /* verilator lint_off UNOPTFLAT */ // FIXME? %Warning-UNOPTFLAT: Circular combinational logic: 'GGG_top.inst_top_scheduler.__Vcellout__gen_phase_check_cross[0].inst_cross__data_out'
    output logic [N-1:0][DATA_WIDTH-1:0] data_out
);

assign data_out[0] = data_in[0];
// always_comb begin
//     for (int i = 1; i < N; i++) begin
//         data_out[i] = combine_flag[i] ? data_out[i-1] : data_in[i];
//     end
// end

genvar gi;
generate
    for (gi = 1; gi < N; gi = gi + 1) begin : gen_cross_talk
        assign data_out[gi] = combine_flag[gi] ? data_out[gi-1] : data_in[gi];
    end
endgenerate

endmodule


// convergence: input is always full but output can be null,.. but it is meaningless.

module cross_shut #(
    parameter N = 4,
    parameter DATA_WIDTH = 16
) (
    input logic [N-1:0] combine_flag, 
    // combine_flag[0] is never used, because there's no 'previous' data for data[0] to combine with.
    input logic [N-1:0][DATA_WIDTH-1:0] data_in,
    output logic [N-1:0][DATA_WIDTH-1:0] data_out
);

genvar gi;
generate
    for (gi = 0; gi < N; gi = gi + 1) begin : gen_cross_shut
        assign data_out[gi] = combine_flag[gi] ? '0 : data_in[gi];
    end
endgenerate

endmodule
