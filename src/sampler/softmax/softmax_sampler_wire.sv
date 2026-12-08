`ifndef SOFTMAX_SAMPLER_WIRE_SV
`define SOFTMAX_SAMPLER_WIRE_SV

typedef struct packed {
    logic [13:0] Global_Vid;
    logic unsigned [3:0] label_num;
    // label_num, use the max label (7 means 8 labels, 0-7)
} SS_VLInfo_type;
// now the softmax sampler only supports 16 labels

typedef struct packed {
    logic [15:0][15:0] energy;
    logic energy_valid;
    SS_VLInfo_type info;
} softmax_sampler_i_type /* verilator public */ ;

typedef struct packed {
    logic busy;
} softmax_sampler_o_front_type;

    typedef struct packed {
        logic [15:0][15:0] energy;
        logic energy_valid;
        // logic energy_ready;
        SS_VLInfo_type info;
    } norm_i_type;

    // commnication within the softmax_sampler is not nessary (the pipeline has same cycle: N//4)

    typedef struct packed {
        logic [15:0][15:0] forwarded_energy;
        logic [15:0] min_energy;
        logic finish;
        SS_VLInfo_type info;
    } norm_o_type;

    typedef struct packed {
        logic [15:0][15:0] energy;
        logic [15:0] min_energy;
        logic start;
        SS_VLInfo_type info;
    } exponential_i_type;

    typedef struct packed {
        logic [3:0][15:0] prob_part;
        logic [1:0] exp_state;
        logic process_end;
        logic [1:0] cnt;
        SS_VLInfo_type info;
    } exponential_o_type;

    typedef struct packed {
        logic [3:0][15:0] prob_part;
        logic [1:0] exp_state;
        logic process_end;
        logic [1:0] cnt;
        SS_VLInfo_type info;
    } prob_psum_i_type;

    typedef struct packed {
        logic [15:0][23:0] psum;
        logic [23:0] fsum;
        logic finish;
        SS_VLInfo_type info;
    } prob_psum_o_type /* verilator public */;

    typedef struct packed {
        logic [15:0][23:0] psum;
        logic [23:0] fsum;
        logic finish;
        SS_VLInfo_type info;
    } random_gen_i_type;

    typedef struct packed {
        logic unsigned [15:0][23:0] psum;
        logic unsigned [23:0] sample_value;
        logic finish;
        SS_VLInfo_type info;

        // front
        // logic busy;
    } random_gen_o_type;

    typedef struct packed {
        logic unsigned [15:0][23:0] psum;
        logic unsigned [23:0] sample_value;
        logic start;
        SS_VLInfo_type info;
    } sample_i_type;

    typedef struct packed {
        SS_VLInfo_type info;
        logic [3:0] sample_result;
        logic sample_finish_flag;
    } sample_o_type;

typedef struct packed {
    SS_VLInfo_type info;
    logic [3:0] sample_result;
    logic sample_finish_flag;
} softmax_sampler_o_type;

`endif // SOFTMAX_SAMPLER_WIRE_SV
