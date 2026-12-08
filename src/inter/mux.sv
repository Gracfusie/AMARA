module mux #(
    parameter WIDTH = 8,      // Data width
    parameter SEL_WIDTH = 3   // Select signal width, supports 2^SEL_WIDTH inputs
) (
    input  logic [(1<<SEL_WIDTH)-1:0][WIDTH-1:0] data_in ,  // Input data array
    input  logic [SEL_WIDTH-1:0] sel,                       // Select signal
    output logic [WIDTH-1:0] data_out                       // Selected output
);

    always_comb begin
        data_out = data_in[sel];
    end

endmodule
