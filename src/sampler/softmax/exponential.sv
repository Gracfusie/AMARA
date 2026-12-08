`include "softmax_sampler_wire.sv"
// `include "exp_F16_lut.sv"

module exponential (
    input clk,
    input rst,
    input psum_busy,
    output norm_stall,
    input exponential_i_type i,
    output exponential_o_type o
);

logic [15:0] energy_buffer [0:15];
SS_VLInfo_type info_buffer;
logic [15:0] min_energy_buffer;
logic process_end;

parameter S_IDLE = 2'b00;
parameter S_FETCHED = 2'b01;
parameter S_WAITING = 2'b10;
logic [1:0] state;

logic [2:0] process_counter;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        state <= S_IDLE;
        process_counter <= '0;
    end
    else if (state == S_IDLE) begin
        if (i.start) begin
            state <= S_FETCHED;
            process_counter <= '0;
        end
    end
    else if (state == S_FETCHED) begin
        if (process_end) begin
            if (psum_busy) begin
                state <= S_WAITING;
                process_counter <= '0;
            end
            else begin
                if (i.start) begin
                    state <= S_FETCHED;
                    process_counter <= '0;
                end
                else begin
                    state <= S_IDLE;
                    process_counter <= '0;
                end
            end
        end
        else begin
            state <= S_FETCHED;
            process_counter <= process_counter + 1;
        end
    end
    else if (state == S_WAITING) begin
        if (psum_busy) begin
            state <= S_WAITING;
            process_counter <= '0;
        end
        else begin
            if (i.start) begin
                state <= S_FETCHED;
                process_counter <= '0;
            end
            else begin
                state <= S_IDLE;
                process_counter <= '0;
            end
        end
    end
end

assign process_end = state == S_FETCHED &&(({3'b0, process_counter} << 2) + 4 > info_buffer.label_num);
assign norm_stall = (state == S_FETCHED && !process_end) || (psum_busy && state != S_IDLE);

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        for (int k = 0; k < 16; k++) begin
            energy_buffer[k] <= '0;
        end
        info_buffer <= '0;
        min_energy_buffer <= '0;
    end
    else if (state == S_IDLE && i.start) begin
        for (int k = 0; k < 16; k++) begin
            energy_buffer[k] <= i.energy[k];
        end
        info_buffer <= i.info;
        min_energy_buffer <= i.min_energy;
    end
    else if (state == S_FETCHED) begin
        if (process_end) begin
            if (psum_busy) begin
                for (int k = 0; k < 16; k++) begin
                    energy_buffer[k] <= '0;
                end
                info_buffer <= info_buffer;
                min_energy_buffer <= '0;
            end
            else begin
                if (i.start) begin
                    for (int k = 0; k < 16; k++) begin
                        energy_buffer[k] <= i.energy[k];
                    end
                    info_buffer <= i.info;
                    min_energy_buffer <= i.min_energy;
                end
                else begin
                    for (int k = 0; k < 16; k++) begin
                        energy_buffer[k] <= '0;
                    end
                    info_buffer <= '0;
                    min_energy_buffer <= '0;
                end
            end
        end
        // else keep 
    end
    else if (state == S_WAITING) begin
        if (!psum_busy) begin
            if (i.start) begin
                for (int k = 0; k < 16; k++) begin
                    energy_buffer[k] <= i.energy[k];
                end
                info_buffer <= i.info;
                min_energy_buffer <= i.min_energy;
            end
            else begin
                for (int k = 0; k < 16; k++) begin
                    energy_buffer[k] <= '0;
                end
                info_buffer <= '0;
                min_energy_buffer <= '0;
            end
        end
    end
end

/////////

logic unsigned [15:0] e_oprand_0;
logic unsigned [15:0] e_oprand_1;
logic unsigned [15:0] e_oprand_2;
logic unsigned [15:0] e_oprand_3;
logic unsigned [15:0] ne_oprand_0;
logic unsigned [15:0] ne_oprand_1;
logic unsigned [15:0] ne_oprand_2;
logic unsigned [15:0] ne_oprand_3;
logic unsigned [15:0] lut_result_0;
logic unsigned [15:0] lut_result_1;
logic unsigned [15:0] lut_result_2;
logic unsigned [15:0] lut_result_3;
logic unsigned [15:0] final_result_0;
logic unsigned [15:0] final_result_1;
logic unsigned [15:0] final_result_2;
logic unsigned [15:0] final_result_3;

always_comb begin
    if ({2'b0, process_counter} * 4 + 0 <= info_buffer.label_num) begin
        e_oprand_0 = energy_buffer[{2'b0, process_counter} * 4 + 0];
    end
    else begin
        e_oprand_0 = '0;
    end
    if ({2'b0, process_counter} * 4 + 1 <= info_buffer.label_num) begin
        e_oprand_1 = energy_buffer[{2'b0, process_counter} * 4 + 1];
    end
    else begin
        e_oprand_1 = '0;
    end
    if ({2'b0, process_counter} * 4 + 2 <= info_buffer.label_num) begin
        e_oprand_2 = energy_buffer[{2'b0, process_counter} * 4 + 2];
    end
    else begin
        e_oprand_2 = '0;
    end
    if ({2'b0, process_counter} * 4 + 3 <= info_buffer.label_num) begin
        e_oprand_3 = energy_buffer[{2'b0, process_counter} * 4 + 3];
    end
    else begin
        e_oprand_3 = '0;
    end

    ne_oprand_0 = e_oprand_0 - min_energy_buffer;
    ne_oprand_1 = e_oprand_1 - min_energy_buffer;
    ne_oprand_2 = e_oprand_2 - min_energy_buffer;
    ne_oprand_3 = e_oprand_3 - min_energy_buffer;
end

    // to make the lut operation more precise, may introduce 'round' 'interpolation' function for lut unit.

exp_F16_lut exp_lut_0 (
    .overflow(|ne_oprand_0[15:11]),
    .din(ne_oprand_0[10:5]),
    .out(lut_result_0)
);

exp_F16_lut exp_lut_1 (
    .overflow(|ne_oprand_1[15:11]),
    .din(ne_oprand_1[10:5]),
    .out(lut_result_1)
);

exp_F16_lut exp_lut_2 (
    .overflow(|ne_oprand_2[15:11]),
    .din(ne_oprand_2[10:5]),
    .out(lut_result_2)
);

exp_F16_lut exp_lut_3 (
    .overflow(|ne_oprand_3[15:11]),
    .din(ne_oprand_3[10:5]),
    .out(lut_result_3)
);

always_comb begin
    final_result_0 = '0;
    final_result_1 = '0;
    final_result_2 = '0;
    final_result_3 = '0;

    if (state == S_FETCHED) begin

        if ({2'b0, process_counter} * 4 + 0 > info_buffer.label_num) begin
            final_result_0 = '0;
        end
        else begin
            final_result_0 = lut_result_0;
        end

        if ({2'b0, process_counter} * 4 + 1 > info_buffer.label_num) begin
            final_result_1 = '0;
        end
        else begin
            final_result_1 = lut_result_1;
        end

        if ({2'b0, process_counter} * 4 + 2 > info_buffer.label_num) begin
            final_result_2 = '0;
        end
        else begin
            final_result_2 = lut_result_2;
        end

        if ({2'b0, process_counter} * 4 + 3 > info_buffer.label_num) begin
            final_result_3 = '0;
        end
        else begin
            final_result_3 = lut_result_3;
        end
    end
end

always_comb begin
    o.exp_state = 2'b0;
    o.cnt = 2'b0;
    o.prob_part = '0;
    o.info = '0;
    o.process_end = 1'b0;
    if (state != 2'b00) begin
        o.exp_state = state;
        o.process_end = process_end;
        o.cnt = process_counter[1:0];
        o.prob_part[0] = final_result_0;
        o.prob_part[1] = final_result_1;
        o.prob_part[2] = final_result_2;
        o.prob_part[3] = final_result_3;
        o.info = info_buffer;
    end
end


endmodule
