`include "softmax_sampler_wire.sv"

module norm (
    input clk,
    input rst,
    input exp_busy,
    output buf_stall,
    input norm_i_type i,
    output norm_o_type o
);

logic [15:0] energy_buffer [0:15];
SS_VLInfo_type info_buffer;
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
        if (i.energy_valid) begin
            state <= S_FETCHED;
            process_counter <= '0;
        end
    end
    else if (state == S_FETCHED) begin
        if (process_end) begin
            if (exp_busy) begin
                state <= S_WAITING;
                process_counter <= '0;
            end
            else begin
                if (i.energy_valid) begin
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
        if (exp_busy) begin
            state <= S_WAITING;
            process_counter <= '0;
        end
        else begin
            if (i.energy_valid) begin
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

assign process_end = state == S_FETCHED && (({3'b0, process_counter} << 2) + 4 > info_buffer.label_num);
assign buf_stall = (state == S_FETCHED && !process_end) || (exp_busy && state != S_IDLE);

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        for (int k = 0; k < 16; k++) begin
            energy_buffer[k] <= '0;
        end
        info_buffer <= '0;
    end
    else if (state == S_IDLE && i.energy_valid) begin
        for (int k = 0; k < 16; k++) begin
            energy_buffer[k] <= i.energy[k];
        end
        info_buffer <= i.info;
    end
    else if (state == S_FETCHED) begin
        if (process_end) begin
            if (!exp_busy) begin
                if (i.energy_valid) begin
                    for (int k = 0; k < 16; k++) begin
                        energy_buffer[k] <= i.energy[k];
                    end
                    info_buffer <= i.info;
                end
                else begin
                    for (int k = 0; k < 16; k++) begin
                        energy_buffer[k] <= '0;
                    end
                    info_buffer <= '0;
                end
            end
        end
        // else keep
    end
    else if (state == S_WAITING) begin
        if (!exp_busy) begin
            if (i.energy_valid) begin
                for (int k = 0; k < 16; k++) begin
                    energy_buffer[k] <= i.energy[k];
                end
                info_buffer <= i.info;
            end
            else begin
                for (int k = 0; k < 16; k++) begin
                    energy_buffer[k] <= '0;
                end
                info_buffer <= '0;
            end
        end 
    end
end

//////////

logic [15:0] min_energy_tmp;

logic [15:0] energy_oprand_0;
logic [15:0] energy_oprand_1;
logic [15:0] energy_oprand_2;
logic [15:0] energy_oprand_3;
logic [15:0] energy_oprand_r;

always_comb begin
    if ({1'b0, process_counter} * 4 + 0 <= info_buffer.label_num) begin
        energy_oprand_0 = energy_buffer[{1'b0, process_counter} * 4 + 0];
    end
    else begin
        energy_oprand_0 = '1;
    end
    if ({1'b0, process_counter} * 4 + 1 <= info_buffer.label_num) begin
        energy_oprand_1 = energy_buffer[{1'b0, process_counter} * 4 + 1];
    end
    else begin
        energy_oprand_1 = '1;
    end
    if ({1'b0, process_counter} * 4 + 2 <= info_buffer.label_num) begin
        energy_oprand_2 = energy_buffer[{1'b0, process_counter} * 4 + 2];
    end
    else begin
        energy_oprand_2 = '1;
    end
    if ({1'b0, process_counter} * 4 + 3 <= info_buffer.label_num) begin
        energy_oprand_3 = energy_buffer[{1'b0, process_counter} * 4 + 3];
    end
    else begin
        energy_oprand_3 = '1;
    end

    if (process_counter == 3'b0) begin
        energy_oprand_r = '1;
    end
    else begin
        energy_oprand_r = min_energy_tmp;
    end
end

wire [15:0] min_energy_01;
assign min_energy_01 = (energy_oprand_0 < energy_oprand_1) ? energy_oprand_0 : energy_oprand_1;
wire [15:0] min_energy_23;
assign min_energy_23 = (energy_oprand_2 < energy_oprand_3) ? energy_oprand_2 : energy_oprand_3;
wire [15:0] min_energy_0123;
assign min_energy_0123 = (min_energy_01 < min_energy_23) ? min_energy_01 : min_energy_23;
wire [15:0] min_energy_stage;
assign min_energy_stage = (min_energy_0123 < energy_oprand_r) ? min_energy_0123 : energy_oprand_r;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        min_energy_tmp <= '0;
    end
    else if (state == S_FETCHED) begin
        min_energy_tmp <= min_energy_stage;
    end
    else if (state == S_WAITING && exp_busy) begin
        min_energy_tmp <= min_energy_tmp;
    end
    else begin
        min_energy_tmp <= '0;
    end
end

logic ready_condition;
always_comb begin
    ready_condition = 1'b0;
    o.min_energy = '0;
    if (state == S_FETCHED && process_end && !exp_busy) begin
        ready_condition = 1'b1;
        o.min_energy = min_energy_stage;
    end
    if (state == S_WAITING && !exp_busy) begin
        ready_condition = 1'b1;
        o.min_energy = min_energy_tmp;
    end

    o.forwarded_energy = '0;
    for (int k = 0; k < 16; k++) begin
        if (ready_condition) begin
            o.forwarded_energy[k] = energy_buffer[k];
        end
    end

    // o.min_energy = '0;
    // if (ready_condition) begin
    //     o.min_energy = min_energy_stage;
    // end

    o.finish = 1'b0;
    if (ready_condition) begin
        o.finish = 1'b1;
    end

    o.info = '0;
    if (ready_condition) begin
        o.info = info_buffer;
    end
end


endmodule
