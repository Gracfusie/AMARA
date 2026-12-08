// Shared test stimulus. Index by simulated time so reset scheduling cannot
// shift one simulator's stream by an edge. One table serves all blocks.
logic [7:0] uniform_table [0:255];
string uniform_path;
initial begin : load_uniform_table
    integer fd, value;
    if (!$value$plusargs("UNIFORM_FILE=%s", uniform_path))
        $fatal(1, "Fixed stimulus requires +UNIFORM_FILE=<256 hex bytes>");
    fd = $fopen(uniform_path, "r");
    if (!fd) $fatal(1, "Cannot open uniform input %s", uniform_path);
    for (int i=0; i<256; i++) begin
        if ($fscanf(fd, "%h", value) != 1 || $isunknown(value) || value < 0 || value > 255)
            $fatal(1, "Invalid uniform byte %0d", i);
        uniform_table[i] = value[7:0];
    end
    if ($fscanf(fd, "%s", uniform_path) == 1) $fatal(1, "Unexpected extra input");
    $fclose(fd);
end
for (genvar b=0; b<B; b++) begin : fixed_rng
    always @(negedge clk) begin
        for (int lane=0; lane<U*2; lane++)
            dut.gen_block[b].inst_rg.urng[lane] = rst ? 8'd0 :
                uniform_table[(int'($time/10) + 37*b + 17*lane) & 255];
    end
end
