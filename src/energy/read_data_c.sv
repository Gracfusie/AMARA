module read_data_c #(
    // parameter LOCAL_VID_WIDTH = 10,
    parameter DATAMEM_ADDR_WIDTH = 13
) (
    input clk,
    input rst,
    input logic stall,
//--------------------------- instr_io ---------------------------//
    // input logic [`INSTR_WIDTH-1:0] instruction_inpipe,
    // input logic dataread_valid_inpipe,
    input logic [DATAMEM_ADDR_WIDTH-1:0] read_data_addr_in,
    // input logic [LOCAL_VID_WIDTH-1:0] local_vid_inpipe,
    // input logic instr_valid_inpipe,
    // input logic last_instr_inpipe,
    // output logic [LOCAL_VID_WIDTH-1:0] local_vid_outpipe,
    // output logic instr_valid_outpipe,
    // output logic last_instr_outpipe,
    input logic en_in,

//--------------------------- mem_ctrl ---------------------------//
    // input logic access_valid_data_inmem, (assume always valid now)
    output logic enread_data_outmem,
    output logic [DATAMEM_ADDR_WIDTH-1:0] read_addr_outmem,

//--------------------------- datapath_ctrl ---------------------------//
    output logic read_sel_outctrl
);


//--------------------------- mem_ctrl_assignment ---------------------------//

always_comb begin
    enread_data_outmem = 1'b0;
    read_addr_outmem = 'h000;

    if (en_in /*&& !stall*/) begin
        enread_data_outmem = 1'b1;
        read_addr_outmem = read_data_addr_in;
    end
end

//--------------------------- mem_info(read_sel) register control ---------------------------//

logic read_sel_reg;
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        read_sel_reg <= 1'b0;
    end
    else if (stall) begin
        read_sel_reg <= read_sel_reg;
    end
    else begin
        read_sel_reg <= enread_data_outmem;
    end
end
assign read_sel_outctrl = read_sel_reg;

endmodule
