module mux_onehot #(
    parameter WIDTH = 8,      // Data width
    parameter NUM_INPUTS = 4  // Number of inputs, select signal width is NUM_INPUTS
) (
    input  logic [NUM_INPUTS-1:0][WIDTH-1:0] data_in ,  // Input data array
    input  logic [NUM_INPUTS-1:0] sel_onehot,           // One-hot select signal
    output logic [WIDTH-1:0] data_out                   // Selected output
);

    always_comb begin
        data_out = '0;
        for (int i = 0; i < NUM_INPUTS; i++) begin
            // if (sel_onehot[i]) begin
            //     data_out = data_in[i];
            // end
            data_out |= (sel_onehot[i] ? data_in[i] : '0);
        end
    end

endmodule
