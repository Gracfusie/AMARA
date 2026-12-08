module energy_mixer #(
    parameter DATA_WIDTH = 16
) (
    input clk,
    input rst,
    input stall,
    input en_in,
    input logic signed [DATA_WIDTH-1:0] energy_in,
    input logic signed [DATA_WIDTH-1:0] gumbel_in,
    input logic unsigned [5:0] mix_coeff,
    output logic signed [DATA_WIDTH-1:0] energy_out
    ,
    input logic max_config,
    input logic energy_valid
);

// energy_out = energy_in * (1 - mix_coeff) + gumbel_in * mix_coeff
// TODO: detailed hardware implementation

logic signed [DATA_WIDTH:0] diff;
assign diff = gumbel_in - energy_in;

logic signed [DATA_WIDTH+6:0] prod;
assign prod = diff * $signed({1'b0, mix_coeff});

/* verilator lint_off WIDTHEXPAND */
/* verilator lint_off UNUSEDSIGNAL */
logic signed [DATA_WIDTH+6:0] prod_rounded;
assign prod_rounded = prod + 6'b100000;

logic signed [DATA_WIDTH:0] delta;
assign delta = prod_rounded[DATA_WIDTH+6:6];

/* verilator lint_off UNUSEDSIGNAL */
logic signed [DATA_WIDTH:0] mix_energy_;
assign mix_energy_ = energy_in + delta;

logic signed [DATA_WIDTH-1:0] mix_energy;
assign mix_energy = mix_energy_[DATA_WIDTH-1:0];

logic signed [DATA_WIDTH-1:0] mix_energy_ensured;

assign mix_energy_ensured = energy_valid ? mix_energy : (max_config ? {1'b1, {DATA_WIDTH-1{1'b0}}} : {1'b0, {DATA_WIDTH-1{1'b1}}});

// max_config = 1: output minimum
// max_config = 0: output maximum

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        energy_out <= 'h0;
    end
    else if (stall) begin
        energy_out <= energy_out;
    end
    else if (en_in) begin
        energy_out <= mix_energy_ensured;
    end
end

endmodule

