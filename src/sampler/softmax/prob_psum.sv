`include "softmax_sampler_wire.sv"

module prob_psum (
    input clk,
    input rst,
    input gen_busy,
    output exp_stall,
    input prob_psum_i_type i,
    output prob_psum_o_type o /* verilator public */
);

SS_VLInfo_type info_buffer;
parameter S_IDLE = 2'b00;
parameter S_FETCHED = 2'b01;
parameter S_WAITING = 2'b10;
logic [1:0] state_buffer;
logic [1:0] cnt_signal_buffer;
logic process_end_buffer;

logic [23:0] psum_tmp;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        info_buffer <= '0;
        state_buffer <= 2'b0;
        cnt_signal_buffer <= 2'b0;
        process_end_buffer <= 1'b0;
    end
    else if (i.exp_state != 2'b00) begin
        info_buffer <= i.info;
        state_buffer <= i.exp_state;
        cnt_signal_buffer <= i.cnt;
        process_end_buffer <= i.process_end;
    end
    else begin
        info_buffer <= '0;
        state_buffer <= '0;
        cnt_signal_buffer <= '0;
        process_end_buffer <= 1'b0;
    end
end

assign exp_stall = gen_busy;

//////////

logic unsigned [23:0] psum_oprand_b;
logic unsigned [23:0] psum_s0;
logic unsigned [16:0] psum_p12;
logic unsigned [23:0] psum_s1;
logic unsigned [23:0] psum_s2;
logic unsigned [23:0] psum_s3;

always_comb begin
    psum_oprand_b = '0;
    psum_s0 = '0;
    psum_p12 = '0;
    psum_s1 = '0;
    psum_s2 = '0;
    psum_s3 = '0;

    if (i.exp_state == S_FETCHED) begin
        if (i.cnt == 2'b00) begin
            psum_oprand_b = '0;
        end
        else begin
            psum_oprand_b = psum_tmp;
        end

        psum_s0 = psum_oprand_b + {8'b0, i.prob_part[0]};
        psum_p12 = {1'b0, i.prob_part[1]} + {1'b0, i.prob_part[2]};
        psum_s1 = psum_s0 + {8'b0, i.prob_part[1]};
        psum_s2 = psum_s0 + {7'b0, psum_p12};
        psum_s3 = psum_s2 + {8'b0, i.prob_part[3]};
    end
end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        psum_tmp <= '0;
    end
    else if (i.exp_state == S_FETCHED) begin
        psum_tmp <= psum_s3;
    end
    else begin
        psum_tmp <= '0;
    end
end

logic [23:0] psum_result_reg [0:15];
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        for (int k = 0; k < 16; k++) begin
            psum_result_reg[k] <= '0;
        end
    end
    else if (i.exp_state == S_FETCHED) begin
        psum_result_reg[{2'b0, i.cnt} * 4 + 0] <= psum_s0;
        psum_result_reg[{2'b0, i.cnt} * 4 + 1] <= psum_s1;
        psum_result_reg[{2'b0, i.cnt} * 4 + 2] <= psum_s2;
        psum_result_reg[{2'b0, i.cnt} * 4 + 3] <= psum_s3;
    end
end

always_comb begin
    o.finish = 1'b0;
    o.info = '0;
    o.psum = '0;
    if (state_buffer != S_IDLE) begin
        if ({3'b0, cnt_signal_buffer} * 4 + 4 > info_buffer.label_num || state_buffer == S_WAITING) begin
            if (!gen_busy) begin
                o.finish = 1'b1;
                o.info = info_buffer;
                for (int k = 0; k < 16; k++) begin
                    if (info_buffer.label_num >= k[3:0]) begin
                        o.psum[k] = psum_result_reg[k];
                    end
                end
                o.fsum = psum_result_reg[info_buffer.label_num];
            end
        end
        
    end

end

endmodule
