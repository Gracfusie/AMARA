module round_robin_arbiter #(
    parameter NUM_REQ = 4
) (
    input clk,
    input rst,
    input logic [NUM_REQ-1:0] request,
    output logic [NUM_REQ-1:0] grant
);

logic [NUM_REQ-1:0] masked_request;

logic [NUM_REQ-1:0] masked_request_high_tagged;
logic [NUM_REQ-1:0] masked_grant;

logic [NUM_REQ-1:0] unmasked_request_high_tagged;
logic [NUM_REQ-1:0] unmasked_grant;

logic masked_has_no_request;

logic [NUM_REQ-1:0] pointer_reg;
// the record of previous arbitration (if no request active, retain the register).
always_ff @(posedge clk or posedge rst) begin
    if (rst) begin
        pointer_reg <= {NUM_REQ{1'b1}};
    end
    else begin
        if (!masked_has_no_request) begin
            pointer_reg <= masked_request_high_tagged;
        end
        else begin
            if (|request) begin
                pointer_reg <= unmasked_request_high_tagged;
            end
            else begin
                pointer_reg <= pointer_reg;
            end
        end
    end
end

// priority arbitration (masked request)
// the 

always_comb begin
    masked_request = request & pointer_reg;
    for (int i = 0; i < NUM_REQ; i++) begin
        masked_request_high_tagged[i] = 1'b0;
    end
    for (int i = 1; i < NUM_REQ; i++) begin
        masked_request_high_tagged[i] = masked_request[i-1] | masked_request_high_tagged[i-1];
    end
    // %Warning-ALWCOMBORDER:  Always_comb variable driven after use: 'masked_request_high_tagged'

    masked_grant = masked_request & ~masked_request_high_tagged;
end

// default priority arbitration (unmasked request)

always_comb begin
    for (int i = 0; i < NUM_REQ; i++) begin
        unmasked_request_high_tagged[i] = 1'b0;
    end
    for (int i = 1; i < NUM_REQ; i++) begin
        unmasked_request_high_tagged[i] = request[i-1] | unmasked_request_high_tagged[i-1];
    end

    unmasked_grant = request & ~unmasked_request_high_tagged;
end

assign masked_has_no_request = ~(|masked_request);
assign grant = ({NUM_REQ{masked_has_no_request}} & unmasked_grant) | masked_grant;
// <=> assign grant = masked_has_no_request ? unmasked_grant : masked_grant;


endmodule
