module phase_finish_check (
    input clk,
    input rst,

    input logic part_enable,

    input logic [9:0] target_variable_id_inctrl,
    input logic phase_max_reach_flag_inctrl,

    input logic refresh_inctrl,
    
    input logic exe_fin_state_in,
    input logic [9:0] exe_fin_id_in,

    output logic unit_phase_finish_out
);

localparam S_IDLE = 2'b00;
localparam S_CHECK = 2'b01;
localparam S_FINISH = 2'b11;
logic [1:0] state;

always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        state <= S_IDLE;
    end
    else if (state == S_IDLE) begin
        if (part_enable) begin
            if (phase_max_reach_flag_inctrl) begin
                // FIXME: this logic is incorrect because conditional signal is triggered at the beginning.
                state <= S_CHECK;
            end
        end
    end
    else if (state == S_CHECK) begin
        if (part_enable) begin
            if (exe_fin_state_in && (exe_fin_id_in == target_variable_id_inctrl)) begin
                state <= S_FINISH;
            end
        end
    end
    else if (state == S_FINISH) begin
        if (refresh_inctrl) begin
            state <= S_IDLE;
        end
    end
end

assign unit_phase_finish_out = (state == S_FINISH);


endmodule
