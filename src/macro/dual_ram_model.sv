module dual_ram_model #(
    parameter ADDR_WIDTH = 8,
    parameter MEM_SIZE = 1 << ADDR_WIDTH,
    parameter type T = logic [31:0],
    parameter string INIT_FILE = ""
)(
    input clk,
    input en, // chip select

    // Write port
    input [ADDR_WIDTH-1:0] w_addr,
    input we, // write enable
    input T w_data,

    // Read port
    input [ADDR_WIDTH-1:0] r_addr,
    input re,
    output T r_data
);

T mem [0:MEM_SIZE-1] /* verilator public */;

initial begin
    // for (int i = 0; i < MEM_SIZE; i++) begin
    //     mem[i] = 'h0;
    // end
    if (INIT_FILE != "") begin
        $readmemh(INIT_FILE, mem);
    end
end
// task automatic load_from_file(string fname);
//     $readmemh(fname, mem);
// endtask

always @(posedge clk) begin : MEM_WRITE
    if (en && we) begin
        mem[w_addr] <= w_data;
    end
end

// assign r_data = mem[r_addr];
// always @(posedge clk) begin : MEM_READ
//     if (en && re) begin
//         r_data <= mem[r_addr];
//     end
// end
always_comb begin : MEM_READ
    if (en && re) begin
        r_data = mem[r_addr];
    end
    else begin
        r_data = '0;
    end
end

endmodule
