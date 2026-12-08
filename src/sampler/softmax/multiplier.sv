module multiplier (
    input clk,
    input [23:0] a,
    input [11:0] b,
    input en,
    output logic [35:0] product
    // output finish
);

logic [23:0] a_reg;
logic [11:0] b_reg;
// logic en_reg;

// logic [23:0] a_reg_2;
// logic [11:0] b_reg_2;
// logic en_reg_2;

// logic [23:0] a_reg_3;
// logic [11:0] b_reg_3;
// logic en_reg_3;

always_ff @(posedge clk) begin
    if (en) begin
        a_reg <= a;
        b_reg <= b;
        // en_reg <= en;
    end
    else begin
        a_reg <= '0;
        b_reg <= '0;
        // en_reg <= 1'b0;
    end
end

// always_ff @(posedge clk) begin
//     if (en_reg) begin
//         a_reg_2 <= a_reg;
//         b_reg_2 <= b_reg;
//         en_reg_2 <= en_reg;
//     end 
//     else begin
//         a_reg_2 <= '0;
//         b_reg_2 <= '0;
//         en_reg_2 <= 1'b0;
//     end
// end

// always_ff @(posedge clk) begin
//     if (en_reg_2) begin
//         a_reg_3 <= a_reg_2;
//         b_reg_3 <= b_reg_2;
//         en_reg_3 <= en_reg_2;
//     end 
//     else begin
//         a_reg_3 <= '0;
//         b_reg_3 <= '0;
//         en_reg_3 <= 1'b0;
//     end
// end

// assign finish = en_reg_3;
assign product = a_reg * b_reg;
// temporary reduced implementation, only for simulation.

endmodule
