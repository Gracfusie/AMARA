//--------------------------- energy_buffer_c ---------------------------//
// author   : Zhan Chen
// date     : 2025-10-30
// lastEdit : 2025-11-6
// describe : Energy Buffer (Ctrl)

module energy_buffer_c #(
    parameter LOCAL_VID_WIDTH = 12,
    parameter LABEL_WIDTH = 8
) (
    input clk,
    input rst,
    input stall,
    // just Handshake signal between energy unit and sampler: buffer has data is ready, and sampler is busy or idle.
    input [LABEL_WIDTH-1:0] batch_size_config,

    input logic phase_end_in,
    input logic [LOCAL_VID_WIDTH-1:0] vid_in,
    input logic batchfin_in,
    input logic varfin_in,
    output logic phase_end_out,
    output logic with_vid_out,
    output logic [LOCAL_VID_WIDTH-1:0] vid_out,
    output logic [LABEL_WIDTH-1:0] batch_out
    // "batch" is used as base label info.
);

logic phase_end_reg;
assign phase_end_out = phase_end_reg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        phase_end_reg <= 1'b0;
    end
    else if (stall) begin
        phase_end_reg <= phase_end_reg;
    end
    else if (phase_end_in) begin
        phase_end_reg <= 1'b1;
    end
    else begin
        phase_end_reg <= 1'b0;
    end
end

logic with_vid_reg;
assign with_vid_out = with_vid_reg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        with_vid_reg <= 1'b0;
    end
    else if (stall) begin
        with_vid_reg <= with_vid_reg;
    end
    else if (varfin_in) begin
        with_vid_reg <= 1'b1;
    end
    else if (batchfin_in) begin
        with_vid_reg <= 1'b0;
    end
    // Keep the packet type with the buffered energy until a new packet arrives.
    // The output may remain valid after the finish instruction has advanced.
end

logic [LOCAL_VID_WIDTH-1:0] vid_reg;
assign vid_out = vid_reg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        vid_reg <= 'h0;
    end
    else if (stall) begin
        vid_reg <= vid_reg;
    end
    else if (varfin_in) begin
        vid_reg <= vid_in;
    end
end


logic unsigned [LABEL_WIDTH-1:0] batch_counter;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        batch_counter <= 'h0;
    end
    else if (stall) begin
        batch_counter <= batch_counter;
    end
    else if (batchfin_in) begin
        batch_counter <= batch_counter + batch_size_config;
    end
    else if (varfin_in) begin
        batch_counter <= 'h0;
    end
end
logic unsigned [LABEL_WIDTH-1:0] batch_reg;
assign batch_out = batch_reg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        batch_reg <= 'h0;
    end
    else if (stall) begin
        batch_reg <= batch_reg;
    end
    else if (batchfin_in || varfin_in) begin
        batch_reg <= batch_counter;
    end
end

endmodule
