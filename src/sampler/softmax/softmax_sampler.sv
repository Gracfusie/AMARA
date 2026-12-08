`include "softmax_sampler_wire.sv"
// `include "norm.sv"
// `include "exponential.sv"
// `include "prob_psum.sv"
// `include "random_gen.sv"
// `include "sample.sv"

module softmax_sampler (
    input clk,
    input rst,
    input softmax_sampler_i_type i,
    output softmax_sampler_o_front_type o_front,
    output softmax_sampler_o_type o
);

norm_i_type norm_i;
norm_o_type norm_o;
exponential_i_type exponential_i;
exponential_o_type exponential_o;
prob_psum_i_type prob_psum_i;
prob_psum_o_type prob_psum_o;
random_gen_i_type random_gen_i;
random_gen_o_type random_gen_o;
sample_i_type sample_i;
sample_o_type sample_o;

// logic [15:0] debug_energy_input [15:0]; 
// always_comb begin
//     for (int k = 0; k < 16; k++) begin
//         debug_energy_input[k] = i.energy[k];
//     end        
// end

always_comb begin
    norm_i.energy = i.energy;
    norm_i.energy_valid = i.energy_valid;
    norm_i.info = i.info;

    exponential_i.energy = norm_o.forwarded_energy;
    exponential_i.min_energy = norm_o.min_energy;
    exponential_i.start = norm_o.finish;
    exponential_i.info = norm_o.info;

    prob_psum_i.prob_part = exponential_o.prob_part;
    prob_psum_i.exp_state = exponential_o.exp_state;
    prob_psum_i.process_end = exponential_o.process_end;
    prob_psum_i.cnt = exponential_o.cnt;
    prob_psum_i.info = exponential_o.info;

    random_gen_i.psum = prob_psum_o.psum;
    random_gen_i.fsum = prob_psum_o.fsum;
    random_gen_i.finish = prob_psum_o.finish;
    random_gen_i.info = prob_psum_o.info;

    sample_i.psum = random_gen_o.psum;
    sample_i.sample_value = random_gen_o.sample_value;
    sample_i.start = random_gen_o.finish;
    sample_i.info = random_gen_o.info;
    /// ??? = random_gen_o.busy;

    o.info = sample_o.info;
    o.sample_result = sample_o.sample_result;
    o.sample_finish_flag = sample_o.sample_finish_flag;
    
    o_front = norm_buf_busy;
end

logic norm_buf_busy;
logic exp_norm_busy;
logic psum_exp_busy;
logic gen_psum_busy;
logic sample_gen_busy;

norm norm_inst (
    .clk(clk),
    .rst(rst),
    .exp_busy(exp_norm_busy),
    .buf_stall(norm_buf_busy),
    .i(norm_i),
    .o(norm_o)
);

exponential exponential_inst (
    .clk(clk),
    .rst(rst),
    .psum_busy(psum_exp_busy),
    .norm_stall(exp_norm_busy),
    .i(exponential_i),
    .o(exponential_o)
);

prob_psum prob_psum_inst (
    .clk(clk),
    .rst(rst),
    .gen_busy(gen_psum_busy),
    .exp_stall(psum_exp_busy),
    .i(prob_psum_i),
    .o(prob_psum_o)
);

// logic random_gen_busy;
// assign random_gen_busy = random_gen_o.busy;

random_gen random_gen_inst (
    .clk(clk),
    .rst(rst),
    .sample_busy(sample_gen_busy),
    .psum_stall(gen_psum_busy),
    .i(random_gen_i),
    .o(random_gen_o)
);

sample sample_inst (
    .clk(clk),
    .rst(rst),
    .gen_stall(sample_gen_busy),
    .i(sample_i),
    .o(sample_o)
);



endmodule
