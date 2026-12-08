// Replace each specialized leaf with a 1R1W asynchronous-read SRAM view.
// Generic DC runs preserve the leaf and account for its capacity separately.
(* black_box *) module amara_sram_1r1w #(parameter AW=8, DW=8) (
    input clk, we, input [AW-1:0] wa, ra, input [DW-1:0] wd, output [DW-1:0] rd
);
`ifdef AMARA_SRAM_MODEL
    logic [DW-1:0] words [0:(1<<AW)-1];
    always_ff @(posedge clk) if (we) words[wa] <= wd;
    assign rd=words[ra];
`endif
endmodule

module amara_label_sram #(parameter AW=8,DW=8) (
    input clk,we,re, input [AW-1:0] wa,ra, input [DW-1:0] wd, output [DW-1:0] rd,
    input load_en, input [15:0] load_addr, input [37:0] load_data
);
    wire [DW-1:0] data;
    amara_sram_1r1w #(.AW(AW),.DW(DW)) array (
        .clk(clk),.we(load_en || we),.wa(load_en ? load_addr[AW-1:0] : wa),
        .wd(load_en ? load_data[DW-1:0] : wd),.ra(ra),.rd(data));
    assign rd=re ? data : '0;
endmodule

// Registered-read image macro boundary includes the ram_model output stage.
(* black_box *) module amara_image_sram #(parameter AW=8,DW=8) (
    input clk,rst,en, input [AW-1:0] addr, output logic [DW-1:0] data,
    input load_en, input [15:0] load_addr, input [37:0] load_data
);
`ifdef AMARA_SRAM_MODEL
    logic [DW-1:0] words [0:(1<<AW)-1];
    always_ff @(posedge clk) if (load_en) words[load_addr[AW-1:0]] <= load_data[DW-1:0];
    always @(posedge clk or negedge rst)
        if (rst) data<='0; else if (en) data<=words[addr];
`endif
endmodule

// Each source bank accepts at most one publication per cycle. Published bits
// need asynchronous reset and one combinational read per EU. Partition them
// into short register words to share the write decoder across the read ports.
module amara_history_bank #(parameter AW=8,READERS=8) (
    input clk,rst,publish,input [AW-1:0] row,
    input [READERS-1:0][AW-1:0] lookup,output logic [READERS-1:0] seen,
    output logic version
);
    localparam LOW=(AW>4 ? 4 : AW);
    localparam WORDS=1<<(AW-LOW);
    wire [WORDS-1:0][(1<<LOW)-1:0] published,versions;
    for (genvar w=0;w<WORDS;w++) begin : gen_word
        logic [(1<<LOW)-1:0] present,parity;
        always_ff @(posedge clk or posedge rst)
            if (rst) begin present<='0; parity<='0; end
            else if (publish && (row>>LOW)==w) begin
                present[row[LOW-1:0]]<=1'b1;
                parity[row[LOW-1:0]]<=~parity[row[LOW-1:0]];
            end
        assign published[w]=present;
        assign versions[w]=parity;
    end
    for (genvar c=0;c<READERS;c++)
        assign seen[c]=published[lookup[c]>>LOW][lookup[c][LOW-1:0]];
    assign version=versions[row>>LOW][row[LOW-1:0]];
endmodule

// Large history banks pack 16 GIDs into a read-modify-write word.
// The publisher reads both bitmaps. Each independent miss lane needs one
// read replica of the published bitmap. All copies receive the same write.
module amara_sram_history_bank #(parameter AW=11, READERS=8) (
    input clk,rst,publish, input [AW-1:0] row,
    input [READERS-1:0][AW-1:0] lookup, output logic [READERS-1:0] seen,
    output logic version
);
    localparam ROW_AW=AW-4;
    wire [ROW_AW-1:0] write_row=row[AW-1:4];
    wire we=publish && !rst;
    logic [(1<<ROW_AW)-1:0] initialized;
    always_ff @(posedge clk or posedge rst)
        if (rst) initialized<='0;
        else if (publish) initialized[write_row]<=1'b1;

    wire [31:0] stored;
    wire [31:0] previous=initialized[write_row] ? stored : 32'b0;
    wire [15:0] bit_mask=16'b1 << row[3:0];
    wire [15:0] next_seen=previous[15:0] | bit_mask;
    wire [15:0] next_versions=previous[31:16] ^ bit_mask;
    assign version=previous[16+row[3:0]];
    amara_sram_1r1w #(.AW(ROW_AW),.DW(32)) publisher (
        .clk(clk),.we(we),.wa(write_row),.wd({next_versions,next_seen}),.ra(write_row),.rd(stored));
    for (genvar c=0;c<READERS;c++) begin : gen_reader
        wire [ROW_AW-1:0] read_row=lookup[c][AW-1:4];
        wire [15:0] values;
        amara_sram_1r1w #(.AW(ROW_AW),.DW(16)) published_copy (
            .clk(clk),.we(we),.wa(write_row),.wd(next_seen),.ra(read_row),.rd(values));
        assign seen[c]=initialized[read_row] && values[lookup[c][3:0]];
    end
endmodule
