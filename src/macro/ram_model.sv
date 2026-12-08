module ram_model #(
    // parameter DATA_WIDTH = 32,
    parameter ADDR_WIDTH = 8,
    parameter MEM_SIZE = 1 << ADDR_WIDTH,
    parameter type T = logic [31:0],
    parameter INIT_FILE = ""
    
    // 32bit, 10bit addr, 1KByte
)(
    input clk,
    input rst,
    input [ADDR_WIDTH-1:0] addr,
    input en, // chip select
    input we, // write enable
    
    input T din,
    output T dout 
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
        mem[addr] <= din;
    end
end

always @(posedge clk or negedge rst) begin : MEM_READ
    if (rst) begin
        dout <= 'h0;
    end
    else if (en && !we) begin
        dout <= mem[addr];
    end
end

endmodule
