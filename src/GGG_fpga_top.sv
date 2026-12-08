//--------------------------- GGG_fpga_top ---------------------------//
// FPGA workflow wrapper: exposes a simple memory-mapped debug/load interface
// to GLMEM/LLMEM/DMEM/IROM paths in GGG_top.

module GGG_fpga_top #(
    // parameter string INIT_FILE_PREFIX = "../hex/",
    parameter B = 2,
    parameter U = 4,
    parameter N = 2,
    parameter DMEM_ADDR_W = 13,
    parameter DMEM_DATA_W = 16,
    parameter LLMEM_ADDR_W = 12,
    parameter LLMEM_DATA_W = 8,
    parameter LLMEM_SUB_NUM = 4,
    parameter GLMEM_ADDR_W = 12,
    parameter GLMEM_DATA_W = 8,
    parameter GLMEM_SUB_NUM = B*2,
    parameter IROM_ADDR_W = 14,
    parameter IROM_DATA_W = 20,
    parameter bit BRAM_USE_CLK2X = 1'b0,
    parameter MEM_ADDR_W = 24,
    parameter MEM_DATA_W = 32
) (
    input logic clk,
    input logic rst,
    input logic clk_2x,

    input logic mem_req,
    input logic mem_we,
    input logic [MEM_ADDR_W-1:0] mem_addr,
    input logic [MEM_DATA_W-1:0] mem_wdata,
    output logic mem_rvalid,
    output logic [MEM_DATA_W-1:0] mem_rdata
);

localparam int TYPE_W = 2;
localparam int BLK_W = 4;
localparam int UNIT_W = 4;
localparam int LANE_W = 2;

localparam logic [TYPE_W-1:0] MEM_GLMEM = 2'd0;
localparam logic [TYPE_W-1:0] MEM_LLMEM = 2'd1;
localparam logic [TYPE_W-1:0] MEM_DMEM  = 2'd2;
localparam logic [TYPE_W-1:0] MEM_IROM  = 2'd3;

logic [TYPE_W-1:0] req_type;
logic [BLK_W-1:0] req_block;
logic [UNIT_W-1:0] req_unit;
logic [LANE_W-1:0] req_lane;

always_comb begin
    req_type = mem_addr[MEM_ADDR_W-1 -: TYPE_W];
    req_block = mem_addr[MEM_ADDR_W-TYPE_W-1 -: BLK_W];
    req_unit = mem_addr[MEM_ADDR_W-TYPE_W-BLK_W-1 -: UNIT_W];
    req_lane = mem_addr[MEM_ADDR_W-TYPE_W-BLK_W-UNIT_W-1 -: LANE_W];
end

logic fpga_glmem_rd_req;
logic fpga_glmem_wr_req;
logic [GLMEM_ADDR_W-1:0] fpga_glmem_addr;
logic [GLMEM_DATA_W-1:0] fpga_glmem_wdata;
logic fpga_glmem_rd_grant;
logic fpga_glmem_wr_grant;
logic [GLMEM_DATA_W-1:0] fpga_glmem_rdata;

logic [B-1:0] fpga_llmem_rd_req;
logic [B-1:0] fpga_llmem_wr_req;
logic [B-1:0][LLMEM_ADDR_W-1:0] fpga_llmem_addr;
logic [B-1:0][LLMEM_DATA_W-1:0] fpga_llmem_wdata;
logic [B-1:0] fpga_llmem_rd_grant;
logic [B-1:0] fpga_llmem_wr_grant;
logic [B-1:0][LLMEM_DATA_W-1:0] fpga_llmem_rdata;
logic [B-1:0][GLMEM_ADDR_W:0] fpga_dtt_rdata;

logic [B-1:0][U-1:0] fpga_dmem_rd_en;
logic [B-1:0][U-1:0] fpga_dmem_wr_en;
logic [B-1:0][U-1:0][DMEM_ADDR_W-1:0] fpga_dmem_addr;
logic [B-1:0][U-1:0][N-1:0][DMEM_DATA_W-1:0] fpga_dmem_wdata;
logic [B-1:0][U-1:0][N-1:0][DMEM_DATA_W-1:0] fpga_dmem_rdata;
logic [B-1:0][U-1:0] fpga_dmem_rvalid;

logic [B-1:0][U-1:0] fpga_irom_rd_en;
logic [B-1:0][U-1:0] fpga_irom_wr_en;
logic [B-1:0][U-1:0][IROM_ADDR_W-1:0] fpga_irom_addr;
logic [B-1:0][U-1:0][IROM_DATA_W-1:0] fpga_irom_wdata;
logic [B-1:0][U-1:0][IROM_DATA_W-1:0] fpga_irom_rdata;
logic [B-1:0][U-1:0] fpga_irom_rvalid;

logic [BLK_W-1:0] sel_block;
logic [UNIT_W-1:0] sel_unit;
logic [LANE_W-1:0] sel_lane;

always_comb begin
    fpga_glmem_rd_req = 1'b0;
    fpga_glmem_wr_req = 1'b0;
    fpga_glmem_addr = mem_addr[GLMEM_ADDR_W-1:0];
    fpga_glmem_wdata = mem_wdata[GLMEM_DATA_W-1:0];

    fpga_llmem_rd_req = '0;
    fpga_llmem_wr_req = '0;
    fpga_llmem_addr = '0;
    fpga_llmem_wdata = '0;

    fpga_dmem_rd_en = '0;
    fpga_dmem_wr_en = '0;
    fpga_dmem_addr = '0;
    fpga_dmem_wdata = '0;

    fpga_irom_rd_en = '0;
    fpga_irom_wr_en = '0;
    fpga_irom_addr = '0;
    fpga_irom_wdata = '0;

    sel_block = req_block;
    sel_unit = req_unit;
    sel_lane = req_lane;

    if (mem_req) begin
        case (req_type)
            MEM_GLMEM: begin
                fpga_glmem_rd_req = !mem_we;
                fpga_glmem_wr_req = mem_we;
            end
            MEM_LLMEM: begin
                if (sel_block < B) begin
                    fpga_llmem_addr[sel_block] = mem_addr[LLMEM_ADDR_W-1:0];
                    fpga_llmem_wdata[sel_block] = mem_wdata[LLMEM_DATA_W-1:0];
                    fpga_llmem_rd_req[sel_block] = !mem_we;
                    fpga_llmem_wr_req[sel_block] = mem_we;
                end
            end
            MEM_DMEM: begin
                if ((sel_block < B) && (sel_unit < U) && (sel_lane < N)) begin
                    fpga_dmem_addr[sel_block][sel_unit] = mem_addr[DMEM_ADDR_W-1:0];
                    fpga_dmem_wdata[sel_block][sel_unit][sel_lane] = mem_wdata[DMEM_DATA_W-1:0];
                    fpga_dmem_rd_en[sel_block][sel_unit] = !mem_we;
                    fpga_dmem_wr_en[sel_block][sel_unit] = mem_we;
                end
            end
            MEM_IROM: begin
                if ((sel_block < B) && (sel_unit < U)) begin
                    fpga_irom_addr[sel_block][sel_unit] = mem_addr[IROM_ADDR_W-1:0];
                    fpga_irom_wdata[sel_block][sel_unit] = mem_wdata[IROM_DATA_W-1:0];
                    fpga_irom_rd_en[sel_block][sel_unit] = !mem_we;
                    fpga_irom_wr_en[sel_block][sel_unit] = mem_we;
                end
            end
            default: begin
            end
        endcase
    end
end

`ifdef FPGA_WORKFLOW
always_comb begin
    mem_rvalid = 1'b0;
    mem_rdata = '0;

    case (req_type)
        MEM_GLMEM: begin
            mem_rvalid = fpga_glmem_rd_grant;
            mem_rdata[GLMEM_DATA_W-1:0] = fpga_glmem_rdata;
        end
        MEM_LLMEM: begin
            if (sel_block < B) begin
                mem_rvalid = fpga_llmem_rd_grant[sel_block];
                mem_rdata[LLMEM_DATA_W-1:0] = fpga_llmem_rdata[sel_block];
            end
        end
        MEM_DMEM: begin
            if ((sel_block < B) && (sel_unit < U) && (sel_lane < N)) begin
                mem_rvalid = fpga_dmem_rvalid[sel_block][sel_unit];
                mem_rdata[DMEM_DATA_W-1:0] = fpga_dmem_rdata[sel_block][sel_unit][sel_lane];
            end
        end
        MEM_IROM: begin
            if ((sel_block < B) && (sel_unit < U)) begin
                mem_rvalid = fpga_irom_rvalid[sel_block][sel_unit];
                mem_rdata[IROM_DATA_W-1:0] = fpga_irom_rdata[sel_block][sel_unit];
            end
        end
        default: begin
            mem_rvalid = 1'b0;
            mem_rdata = '0;
        end
    endcase
end
`else
always_comb begin
    mem_rvalid = 1'b0;
    mem_rdata = '0;
end
`endif

GGG_top #(
    // .INIT_FILE_PREFIX(INIT_FILE_PREFIX),
    .B(B),
    .U(U),
    .N(N),
    .DMEM_ADDR_W(DMEM_ADDR_W),
    .DMEM_DATA_W(DMEM_DATA_W),
    .LLMEM_ADDR_W(LLMEM_ADDR_W),
    .LLMEM_DATA_W(LLMEM_DATA_W),
    .LLMEM_SUB_NUM(LLMEM_SUB_NUM),
    .GLMEM_ADDR_W(GLMEM_ADDR_W),
    .GLMEM_DATA_W(GLMEM_DATA_W),
    .GLMEM_SUB_NUM(GLMEM_SUB_NUM),
    .IROM_ADDR_W(IROM_ADDR_W),
    .IROM_DATA_W(IROM_DATA_W),
    .BRAM_USE_CLK2X(BRAM_USE_CLK2X)
) u_core (
    .clk(clk),
    .rst(rst)
`ifdef FPGA_WORKFLOW
    ,
    .clk_2x(clk_2x),

    .fpga_glmem_rd_req_i(fpga_glmem_rd_req),
    .fpga_glmem_wr_req_i(fpga_glmem_wr_req),
    .fpga_glmem_addr_i(fpga_glmem_addr),
    .fpga_glmem_wdata_i(fpga_glmem_wdata),
    .fpga_glmem_rd_grant_o(fpga_glmem_rd_grant),
    .fpga_glmem_wr_grant_o(fpga_glmem_wr_grant),
    .fpga_glmem_rdata_o(fpga_glmem_rdata),

    .fpga_llmem_rd_req_i(fpga_llmem_rd_req),
    .fpga_llmem_wr_req_i(fpga_llmem_wr_req),
    .fpga_llmem_addr_i(fpga_llmem_addr),
    .fpga_llmem_wdata_i(fpga_llmem_wdata),
    .fpga_llmem_rd_grant_o(fpga_llmem_rd_grant),
    .fpga_llmem_wr_grant_o(fpga_llmem_wr_grant),
    .fpga_llmem_rdata_o(fpga_llmem_rdata),
    .fpga_dtt_rdata_o(fpga_dtt_rdata),

    .fpga_dmem_rd_en_i(fpga_dmem_rd_en),
    .fpga_dmem_wr_en_i(fpga_dmem_wr_en),
    .fpga_dmem_addr_i(fpga_dmem_addr),
    .fpga_dmem_wdata_i(fpga_dmem_wdata),
    .fpga_dmem_rdata_o(fpga_dmem_rdata),
    .fpga_dmem_rvalid_o(fpga_dmem_rvalid),

    .fpga_irom_rd_en_i(fpga_irom_rd_en),
    .fpga_irom_wr_en_i(fpga_irom_wr_en),
    .fpga_irom_addr_i(fpga_irom_addr),
    .fpga_irom_wdata_i(fpga_irom_wdata),
    .fpga_irom_rdata_o(fpga_irom_rdata),
    .fpga_irom_rvalid_o(fpga_irom_rvalid)
`endif
);

endmodule
