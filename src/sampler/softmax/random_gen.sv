`include "softmax_sampler_wire.sv"
// `include "multiplier.sv"

module random_gen (
    input clk,
    input rst,
    input sample_busy,
    output psum_stall,
    input random_gen_i_type i,
    output random_gen_o_type o 
);

logic [23:0] psum_buffer [0:15];
SS_VLInfo_type info_buffer;

logic [11:0] a_random_number /* verilator public */; // uniform random number, now through internal function to generate
// always_ff @(posedge clk or posedge rst) begin
//     if (rst) begin
//         a_random_number <= '0;
//     end
//     else begin
//         a_random_number <= $random()[23:0];
//     end
// end

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        for (int k = 0; k < 16; k++) begin
            psum_buffer[k] <= '0;
        end
        info_buffer <= '0;
    end
    else if (i.finish) begin
        for (int k = 0; k < 16; k++) begin
            psum_buffer[k] <= i.psum[k];
        end
        info_buffer <= i.info;
    end
end

logic [35:0] mult_result;
logic mult_complete;
logic mult_en;
multiplier mult_inst (
    .clk(clk),
    .a(i.fsum),
    .b(a_random_number),
    .en(mult_en),
    .product(mult_result)
    // .finish(mult_complete)
);

logic [1:0] mult_state;
parameter S_IDLE = 2'b00;
parameter S_MULTING = 2'b01;
parameter S_MULT_COMPLETE = 2'b10;
logic [3:0] mult_counter;
parameter MULT_CYCLES = 4'd5;

// wire debug_finish = i.finish;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        mult_state <= S_IDLE;
        mult_counter <= '0;
    end
    else if (mult_state == S_IDLE && i.finish) begin
        mult_state <= S_MULTING;
        mult_counter <= '0;
    end
    else if (mult_state == S_MULTING) begin
        if (mult_complete) begin
            if (sample_busy) begin
                mult_state <= S_MULT_COMPLETE;
                mult_counter <= '0;
            end
            else begin
                if (i.finish) begin
                    mult_state <= S_MULTING;
                    mult_counter <= '0;
                end
                else begin
                    mult_state <= S_IDLE;
                    mult_counter <= '0;
                end
            end
        end
        else begin
            mult_state <= S_MULTING;
            mult_counter <= mult_counter + 1;
        end
    end 
    else if (mult_state == S_MULT_COMPLETE) begin
        if (sample_busy) begin
            mult_state <= S_MULT_COMPLETE;
            mult_counter <= '0;
        end
        else begin
            if (i.finish) begin
                mult_state <= S_MULTING;
                mult_counter <= '0;
            end
            else begin
                mult_state <= S_IDLE;
                mult_counter <= '0;
            end
        end
    end
end

assign mult_complete = (mult_state == S_MULTING && mult_counter == MULT_CYCLES - 1);
assign mult_en = (mult_state == S_IDLE && i.finish) || (mult_state == S_MULTING && !mult_complete) || (mult_state == S_MULTING && !sample_busy && mult_complete && i.finish) || (mult_state == S_MULT_COMPLETE && !sample_busy && i.finish); 
// this very complicated mult_en ensures the mult_en is kept high until the multiplier is done.
assign psum_stall = (mult_state == S_MULTING && !mult_complete) || (sample_busy && mult_state != S_IDLE);


// assign o.busy = (mult_state == S_MULTING && !mult_complete);

always_comb begin
    o.psum = '0;
    o.sample_value = '0;
    o.finish = 1'b0;
    o.info = '0;

    if (mult_state == S_MULTING && mult_complete || mult_state == S_MULT_COMPLETE) begin
        for (int k = 0; k < 16; k++) begin
            o.psum[k] = psum_buffer[k];
        end
        o.sample_value = mult_result[35:12];
        o.finish = 1'b1;
        o.info = info_buffer;
    end
    else begin
        o.psum = '0;
        o.sample_value = '0;
        o.finish = 1'b0;
    end 
end

endmodule
