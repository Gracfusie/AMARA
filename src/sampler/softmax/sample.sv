`include "softmax_sampler_wire.sv"

module sample (
    input clk,
    input rst,
    output gen_stall,
    input sample_i_type i,
    output sample_o_type o
);

logic [23:0] psum_buffer [0:15];
logic [23:0] sample_value_buffer;
SS_VLInfo_type info_buffer;

logic sample_complete;
assign gen_stall = (state == S_SAMPLING && !sample_complete);

parameter S_IDLE = 1'b0;
parameter S_SAMPLING = 1'b1;
logic state;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        state <= S_IDLE;
    end
    else if (state == S_IDLE) begin
        if (i.start) begin
            state <= S_SAMPLING;
        end
    end
    else if (state == S_SAMPLING) begin
        if (sample_complete) begin
            state <= S_IDLE;
        end
        else begin
            state <= S_SAMPLING;
        end
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        for (int k = 0; k < 16; k++) begin
            psum_buffer[k] <= '0;
        end
        sample_value_buffer <= '0;
        info_buffer <= '0;
    end
    else if (state == S_IDLE && i.start) begin
        for (int k = 0; k < 16; k++) begin
            psum_buffer[k] <= i.psum[k];
        end
        sample_value_buffer <= i.sample_value;
        info_buffer <= i.info;
    end
    else if (state == S_SAMPLING) begin
        if (sample_complete) begin
            for (int k = 0; k < 16; k++) begin
                psum_buffer[k] <= '0;
            end
            sample_value_buffer <= '0;
            info_buffer <= '0;
        end
        else begin
            for (int k = 0; k < 16; k++) begin
                psum_buffer[k] <= psum_buffer[k];
            end
            sample_value_buffer <= sample_value_buffer;
            info_buffer <= info_buffer;
        end
    end
end

//////////

logic unsigned [3:0] left_bound;
logic unsigned [3:0] right_bound;
logic unsigned [4:0] lr_sum;
logic unsigned [3:0] cur_index;
logic value_get_psum; // greater equal than

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        left_bound <= 4'h0;
        right_bound <= 4'h0;
    end
    else if (state == S_IDLE && i.start) begin
        left_bound <= 4'h0;
        right_bound <= i.info.label_num;
    end
    else if (state == S_SAMPLING && !sample_complete) begin
        if (value_get_psum) begin
            left_bound <= cur_index + 1;
            right_bound <= right_bound;
        end
        else begin
            left_bound <= left_bound;
            right_bound <= cur_index;
        end
    end
    else begin
        left_bound <= left_bound;
        right_bound <= right_bound;
    end
end

always_comb begin
    sample_complete = 1'b0;
    if (state == S_SAMPLING) begin
        if (left_bound >= right_bound) begin
            sample_complete = 1'b1;
            // assert left_bound == right_bound;
        end
        else begin
            sample_complete = 1'b0;
        end
    end

    cur_index = '0;
    lr_sum = '0;
    if (state == S_SAMPLING && !sample_complete) begin
        lr_sum = left_bound + right_bound;
        cur_index = {lr_sum >> 1}[3:0];
    end
    
    value_get_psum = '0;
    if (state == S_SAMPLING && !sample_complete) begin
        if (psum_buffer[cur_index] <= sample_value_buffer) begin
            value_get_psum = 1'b1;
        end
        else value_get_psum = 1'b0;
    end


    o.sample_result = '0; 
    o.sample_finish_flag = 1'b0;
    if (state == S_SAMPLING && sample_complete) begin
        o.sample_result = left_bound;
        o.sample_finish_flag = 1'b1;
    end

    o.info = '0;
    if (state == S_SAMPLING && sample_complete) begin
        o.info = info_buffer;
    end
end



endmodule
