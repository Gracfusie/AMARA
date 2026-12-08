module data_mem_ctrl #(
    parameter DATA_MEM_ADDR_WIDTH = 10,
    parameter DATA_MEM_DATA_WIDTH = 16,
    parameter SINGLE_UNIT_NUM = 2,
    parameter bit BRAM_USE_CLK2X = 1'b0
`ifndef SYNTHESIS
    ,
    parameter idB = 0,
    parameter idU = 0,
    parameter string INIT_FILE_PREFIX = "../hex/"
`endif
) (
    `ifdef AMARA_ASIC
    input logic [74:0] mem_load,
`endif
    input clk,
    input rst,
`ifdef FPGA_WORKFLOW
    input logic clk_2x,
`endif

    input logic read_enable,
    input logic [DATA_MEM_ADDR_WIDTH-1:0] read_addr,
    output logic unsigned [SINGLE_UNIT_NUM-1:0][DATA_MEM_DATA_WIDTH-1:0] read_data
`ifdef FPGA_WORKFLOW
    ,
    input logic ext_read_enable,
    input logic ext_write_enable,
    input logic [DATA_MEM_ADDR_WIDTH-1:0] ext_addr,
    input logic unsigned [SINGLE_UNIT_NUM-1:0][DATA_MEM_DATA_WIDTH-1:0] ext_write_data,
    output logic unsigned [SINGLE_UNIT_NUM-1:0][DATA_MEM_DATA_WIDTH-1:0] ext_read_data,
    output logic ext_read_valid
`endif

    // input logic write_enable,
    // input logic [9:0] write_addr,
    // input logic unsigned [3:0][15:0] write_data,
    // TODO: write-in (load) functionality for data mem.

    // output logic access_valid
);

    logic [DATA_MEM_ADDR_WIDTH-1:0] datamem_addr;
`ifdef FPGA_WORKFLOW
    always_comb begin
        if (ext_read_enable || ext_write_enable) begin
            datamem_addr = ext_addr;
        end
        else begin
            datamem_addr = read_addr;
        end
    end
`else
    assign datamem_addr = read_addr;
`endif

    logic datamem_en;
`ifdef FPGA_WORKFLOW
        assign datamem_en = read_enable || ext_read_enable || ext_write_enable;
`else
        assign datamem_en = read_enable;
`endif
        // assign access_valid = read_enable;

    logic datamem_we;
`ifdef FPGA_WORKFLOW
        assign datamem_we = ext_write_enable;
`else
        assign datamem_we = 1'b0; // read only
`endif

    logic unsigned [SINGLE_UNIT_NUM-1:0][DATA_MEM_DATA_WIDTH-1:0] datamem_outdata;
        always_comb begin
            for (int i = 0; i < SINGLE_UNIT_NUM; i++) begin
                read_data[i] = datamem_outdata[i];
`ifdef FPGA_WORKFLOW
                ext_read_data[i] = datamem_outdata[i];
`endif
            end
        end

`ifdef FPGA_WORKFLOW
    logic ext_read_enable_d;
    always_ff @(posedge clk or posedge rst) begin
        if (rst) begin
            ext_read_enable_d <= 1'b0;
            ext_read_valid <= 1'b0;
        end
        else begin
            ext_read_enable_d <= ext_read_enable && !ext_write_enable;
            ext_read_valid <= ext_read_enable_d;
        end
    end
`endif

`ifdef FPGA_WORKFLOW
    genvar gn;
    generate
        for (gn = 0; gn < SINGLE_UNIT_NUM; gn++) begin : data_mem_bram
            fpga_sp_bram #(
                .ADDR_WIDTH(DATA_MEM_ADDR_WIDTH),
                .DATA_WIDTH(DATA_MEM_DATA_WIDTH),
                .USE_CLK2X(BRAM_USE_CLK2X)
            ) inst_fpga_bram (
                .clk    (clk),
                .clk_2x (clk_2x),
                .rst    (rst),
                .addr   (datamem_addr),
                .en     (datamem_en),
                .we     (datamem_we),
                .din    (ext_write_data[gn]),
                .dout   (datamem_outdata[gn])
            );
        end
    endgenerate
`elsif AMARA_ASIC
    for (genvar gn=0; gn<SINGLE_UNIT_NUM; gn++) begin : gen_asic_memory
        amara_image_sram #(.AW(DATA_MEM_ADDR_WIDTH), .DW(DATA_MEM_DATA_WIDTH)) mem (
            .clk(clk), .rst(rst), .en(datamem_en), .addr(datamem_addr), .data(datamem_outdata[gn]),
            .load_en((mem_load[74] && mem_load[73:70] == 4'd1 && mem_load[59:54] == gn)), .load_addr(mem_load[53:38]), .load_data(mem_load[37:0]));
    end
`elsif SYNTHESIS
    assign datamem_outdata = 'h0;
`else
    genvar gn;
    generate
        for (gn = 0; gn < SINGLE_UNIT_NUM; gn++) begin : data_mem
            ram_model #(
                .ADDR_WIDTH(DATA_MEM_ADDR_WIDTH),
                .T(logic [DATA_MEM_DATA_WIDTH-1:0]),
                .INIT_FILE(
                    $sformatf("%sdatamem_block%0d_unit%0d_%0d.hex", INIT_FILE_PREFIX, idB, idU, gn)
                )
            ) inst_ram_model (
                .clk(clk),
                .rst(rst),
                .addr(datamem_addr),
                .en(datamem_en),
                .we(datamem_we),
                .din({DATA_MEM_DATA_WIDTH{1'b0}}),
                .dout(datamem_outdata[gn])
            );
        end
    endgenerate
`endif

endmodule
