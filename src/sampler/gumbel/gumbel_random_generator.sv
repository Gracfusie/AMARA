module gumbel_random_generator #(
    parameter U = 4,
    parameter D = 16
) (
`ifdef AMARA_ASIC
    input logic [2*U-1:0][7:0] uniform_samples,
`endif
    input clk,
    input rst,
    output logic [U-1:0] gumbel_valid_hso,
    output logic [U*2-1:0][D-1:0] gumbel_o
);

assign gumbel_valid_hso = {U{1'b1}};



logic [7:0] urng [0:U*2-1] /* verilator public_flat */;
`ifdef AMARA_ASIC
for (genvar i=0;i<2*U;i++) assign urng[i]=uniform_samples[i];
`endif
logic signed [D-1:0] gumbel_wire [0:U*2-1];
generate
    for (genvar gi = 0; gi < U*2; gi++) begin : gumbel_gen
        doubleneglog inst_dnlog (
            .uni_rd_indata(urng[gi]),
            .gumbel_rd_outdata(gumbel_wire[gi])
        );
    end
endgenerate


always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        gumbel_o <= 'h0;
    end
    else begin
        for (int gi = 0; gi < U*2; gi++) begin
            gumbel_o[gi] <= gumbel_wire[gi];
        end
    end
end

endmodule
