module ae_tb(input logic clk, input logic rst, input int cycle, output logic done);



int max_sweeps;
string annealing_schedule;
real annealing_init_t_sw;
real annealing_final_t_sw;
int annealing_iter;
int sim_max_config;
logic [5:0] fixed_t_coeff;
logic [5:0] active_t_coeff;
bit annealing_linear_enable;


function automatic logic [5:0] sw_temp_to_t_coeff(input real t_sw);
    real alpha;
    real coeff_real;
    int coeff_int;
    begin
        if (t_sw <= 0.0) begin
            coeff_int = 0;
        end
        else begin
            alpha = t_sw / (1.0 + t_sw);
            coeff_real = alpha * 64.0;
            coeff_int = $rtoi(coeff_real + 0.5);
        end
        if (coeff_int < 0) coeff_int = 0;
        if (coeff_int > 63) coeff_int = 63;
        sw_temp_to_t_coeff = coeff_int[5:0];
    end
endfunction

function automatic real linear_anneal_temp(
    input int sweep_idx,
    input real init_t,
    input real final_t,
    input int total_iters
);
    int clamped_iter;
    int clamped_sweep;
    real ratio;
    begin
        clamped_iter = (total_iters <= 0) ? 1 : total_iters;
        clamped_sweep = sweep_idx;
        if (clamped_sweep < 0) begin
            clamped_sweep = 0;
        end
        if (clamped_sweep >= clamped_iter) begin
            linear_anneal_temp = final_t;
        end
        else begin
            ratio = real'(clamped_sweep) / real'(clamped_iter);
            linear_anneal_temp = init_t + (final_t - init_t) * ratio;
        end
    end
endfunction

//--------------------------- parameter ---------------------------//
`ifndef B
`define B 2
`endif

`ifndef PARTITION
`define PARTITION `B
`endif

`ifndef PHASE_NUMBER
`define PHASE_NUMBER 4
`endif


parameter int B = `PARTITION; 
parameter string INIT_FILE_PREFIX = `AE_IMAGES;

parameter int U = 4;
parameter int N = 2;
parameter int DMEM_ADDR_W = 13;
parameter int DMEM_DATA_W = 16;
parameter int LLMEM_ADDR_W = 12;
parameter int LLMEM_DATA_W = 8;
parameter int LLMEM_SUB_NUM = 4;
`ifdef AE_GLOBAL_ADDR_BITS
parameter int GLMEM_ADDR_W = `AE_GLOBAL_ADDR_BITS;
`else
parameter int GLMEM_ADDR_W = `IADDR_WIDTH - 1;
`endif
parameter int GLMEM_DATA_W = 8;
// parameter int GLMEM_SUB_NUM = 2 << $clog2(B);
parameter int GLMEM_SUB_NUM = 16;
// GLMEM_SUB_NUM must be the power of 2, because it use LSB of address to select sub memory. (And it can be any value under this constraint)
parameter int IROM_ADDR_W = 14;

GGG_top #(
    .INIT_FILE_PREFIX(INIT_FILE_PREFIX),
    .B(B), .U(U), .N(N),
    .DMEM_ADDR_W(DMEM_ADDR_W), // may extend?
    .DMEM_DATA_W(DMEM_DATA_W),
    .LLMEM_ADDR_W(LLMEM_ADDR_W),
    .LLMEM_DATA_W(LLMEM_DATA_W),
    .LLMEM_SUB_NUM(LLMEM_SUB_NUM),
    .GLMEM_ADDR_W(GLMEM_ADDR_W), // cannot extend unless instruction is extended
    .GLMEM_DATA_W(GLMEM_DATA_W),
    .GLMEM_SUB_NUM(GLMEM_SUB_NUM),
    .IROM_ADDR_W(IROM_ADDR_W), .IROM_DATA_W(`INSTR_WIDTH)
) dut (
    .clk(clk),
    .rst(rst)
);

// Set csr values directly (they are not driven in the design yet)
// top_scheduler.comb_flag_csr
// top_scheduler.phase_number_csr
initial begin
    int phases;
    if (!$value$plusargs("PHASE_COUNT=%d", phases)) phases = `PHASE_NUMBER;
    if (phases < 1 || phases > 65535) $fatal(1, "Invalid phase count");
    dut.inst_top_scheduler.phase_number_csr = phases[15:0];
    for (int b = 0; b < B; b++) begin
        dut.inst_top_scheduler.comb_flag_csr[b] = 4'b0;
    end
end

`ifdef AE_FIXED_UNIFORM
`include "fixed_uniform.svh"
`else
// One little-endian 64-bit word per active falling edge and block.
for (genvar b = 0; b < B; b++) begin : stimulus
    string trace_dir;
    int fd;
    logic [63:0] word_in;
    initial if ($value$plusargs("RNG_TRACE=%s", trace_dir)) begin
        fd = $fopen($sformatf("%s/block%0d.hex", trace_dir, b), "r");
        if (!fd) $fatal(1, "Cannot open RNG trace for block %0d", b);
    end
    always @(negedge clk) begin
        if (!rst && fd && $fscanf(fd,"%h",word_in) != 1)
            $fatal(1, "Incomplete RNG trace at cycle %0d block %0d", cycle,b);
        for (int lane=0; lane<U*2; lane++)
            dut.gen_block[b].inst_rg.urng[lane] =
                rst ? 8'd0 : fd ? word_in[8*lane+:8] : 8'($urandom_range(0,255));
    end
end



`endif
//--------------------------- check on module behavior ---------------------------//
//--------------------------- config initialization ---------------------------//

generate
    genvar cfg_b, cfg_u;
    for (cfg_b = 0; cfg_b < B; cfg_b = cfg_b + 1) begin : gen_cfg_b
        for (cfg_u = 0; cfg_u < 4; cfg_u = cfg_u + 1) begin : gen_cfg_u
            initial begin
                dut.gen_block[cfg_b].inst_cu.gen_variable_unit[cfg_u].energy_pair.csr_batch_size = 8'd2;
                dut.gen_block[cfg_b].inst_cu.gen_variable_unit[cfg_u].energy_pair.csr_batch_mask = 2'b00;
                dut.gen_block[cfg_b].inst_cu.gen_variable_unit[cfg_u].energy_pair.csr_batch_offset = 2'b00;
                dut.gen_block[cfg_b].inst_cu.gen_variable_unit[cfg_u].energy_pair.csr_label_id[0] = 8'd0;
                dut.gen_block[cfg_b].inst_cu.gen_variable_unit[cfg_u].energy_pair.csr_label_id[1] = 8'd1;

                // ! Temperature
                dut.gen_block[cfg_b].inst_su.t_coeff_config = active_t_coeff;
                // ~1/6, \beta=5, T=0.2

                dut.gen_block[cfg_b].inst_su.max_config = sim_max_config[0];

                dut.gen_block[cfg_b].inst_su.batch_offset_config = 2'b00;
                dut.gen_block[cfg_b].inst_su.batch_mask_config = 2'b00;
            end

            always @(active_t_coeff) begin
                dut.gen_block[cfg_b].inst_su.t_coeff_config = active_t_coeff;
            end

            always @(sim_max_config) begin
                dut.gen_block[cfg_b].inst_su.max_config = sim_max_config[0];
            end
        end
    end
endgenerate


int sweep_count = 0;
initial begin

    annealing_schedule = "none";
    fixed_t_coeff = 6'd11;
    active_t_coeff = fixed_t_coeff;
    annealing_init_t_sw = 0.2;
    annealing_final_t_sw = 0.2;
    annealing_iter = 1;
    sim_max_config = 1;
    annealing_linear_enable = 1'b0;
    max_sweeps = 10;

    if ($value$plusargs("TEMP_COEFF=%d", fixed_t_coeff)) begin end
    if ($value$plusargs("ANNEALING_SCHEDULE=%s", annealing_schedule)) begin end
    if ($value$plusargs("INIT_T=%f", annealing_init_t_sw)) begin end
    if ($value$plusargs("FINAL_T=%f", annealing_final_t_sw)) begin end
    if ($value$plusargs("ANNEALING_ITER=%d", annealing_iter)) begin end
    if ($value$plusargs("MAX_CONFIG=%d", sim_max_config)) begin end
    if ($value$plusargs("MAX_SWEEPS=%d", max_sweeps)) begin end
    if (max_sweeps < 0) max_sweeps = 10;

    if ((annealing_schedule == "linear") || (annealing_schedule == "LINEAR")) begin
        annealing_linear_enable = 1'b1;
        if (annealing_iter <= 0) annealing_iter = 1;
        active_t_coeff = sw_temp_to_t_coeff(linear_anneal_temp(0, annealing_init_t_sw, annealing_final_t_sw, annealing_iter));
        $display(
            "[ANNEAL] enabled schedule=%s init_t=%0f final_t=%0f annealing_iter=%0d init_coeff=%0d",
            annealing_schedule,
            annealing_init_t_sw,
            annealing_final_t_sw,
            annealing_iter,
            active_t_coeff
        );
    end
    else begin
        active_t_coeff = fixed_t_coeff;
        $display("[ANNEAL] disabled, fixed TEMP_COEFF=%0d", fixed_t_coeff);
    end
    $display("[SAMPLER] MAX_CONFIG=%0d (%s)", sim_max_config, (sim_max_config != 0) ? "max" : "min");
    if (max_sweeps > 0) begin
        $display("[SAMPLER] MAX_SWEEPS=%0d", max_sweeps);
    end

end

always @(posedge clk) begin
    if (!rst && dut.topsche_phase_full_finish) begin
        sweep_count <= sweep_count + 1;
        $display("Sweep %0d finished at cycle %0d", sweep_count + 1, cycle);
        if (annealing_linear_enable)
            active_t_coeff <= sw_temp_to_t_coeff(linear_anneal_temp(sweep_count + 1, annealing_init_t_sw, annealing_final_t_sw, annealing_iter));
        if (sweep_count + 1 == max_sweeps) done <= 1;
    end
end

// Account separately for requests accepted by each EU memory interface.
for (genvar b = 0; b < B; b++) begin : mem_stats
    for (genvar u = 0; u < U; u++) begin
        wire gl_req = dut.vunit_read_glmem_request[b][u];
        wire gl_ack = dut.glmem_grant_vunit_read[b][u];
        wire ll_req = dut.gen_block[b].inst_cu.energy_req_llmem_rd[u];
        wire ll_ack = dut.gen_block[b].inst_cu.energy_res_llmem_access_valid[u];
        int unsigned gl_wait, ll_wait, gl_count, ll_count, samples;
        longint unsigned gl_total, ll_total;
        always @(posedge clk) if (!rst) begin
            if (gl_req || gl_wait != 0) begin
                if (gl_ack) begin gl_count++; gl_total += gl_wait; gl_wait = 0; end
                else gl_wait++;
            end
            if (ll_req || ll_wait != 0) begin
                if (ll_ack) begin ll_count++; ll_total += ll_wait; ll_wait = 0; end
                else ll_wait++;
            end
            if (dut.gen_block[b].inst_su.sample_valid_hso[u] &&
                dut.gen_block[b].inst_su.sort_ready_hsi[u]) samples++;
        end
        final $display("[EU results] samples=%0d gl_requests=%0d gl_wait=%0d ll_requests=%0d ll_wait=%0d",
                       samples, gl_count, gl_total, ll_count, ll_total);
    end
end

`ifdef AE_LABEL_PROFILE
// Simulation-only measurement at the common owner-update interface.
// One write event is one request/grant handshake; blocked cycles exclude service.
generate
    for (genvar rw_b = 0; rw_b < B; rw_b++) begin : gen_rw_profile
        longint unsigned owner_writes, shared_writes, shared_wait_sum, shared_wait_max;
        longint unsigned age [0:3];
        integer dropped;
        always @(posedge clk) begin
            if (rst) begin
                owner_writes=0; shared_writes=0; shared_wait_sum=0; shared_wait_max=0;
                dropped=0;
                for (integer u=0; u<4; u++) age[u]=0;
            end else begin
                for (integer u=0; u<4; u++) begin
                    if (dut.gen_block[rw_b].sort_req_l[u] && dut.gen_block[rw_b].sort_grant_l[u])
                        owner_writes++;
                    if (dut.gen_block[rw_b].sort_req_g[u]) begin
                        if (dut.gen_block[rw_b].sort_grant_g[u]) begin
                            shared_writes++;
                            shared_wait_sum+=age[u];
                            if (age[u]>shared_wait_max) shared_wait_max=age[u];
                            age[u]=0;
                        end else age[u]++;
                    end else if (age[u]!=0) begin
                        dropped++;
                        age[u]=0;
                    end
                end
            end
        end
        final begin
            integer pending;
            pending=0;
            for (integer u=0; u<4; u++) if (age[u]!=0) pending++;
            $display("[RW Profile] block=%0d owner_writes=%0d shared_writes=%0d shared_wait_sum=%0d shared_wait_max=%0d dropped=%0d pending=%0d",
                     rw_b,owner_writes,shared_writes,shared_wait_sum,shared_wait_max,dropped,pending);
        end
    end
endgenerate
`endif

int address_trace_fd;
string address_trace_path;
initial if ($value$plusargs("ADDRESS_TRACE=%s", address_trace_path)) begin
    address_trace_fd = $fopen(address_trace_path, "w");
    if (!address_trace_fd) $fatal(1, "Cannot open memory address trace");
    $fdisplay(address_trace_fd, "cycle,sim_time_ns,sweep,block,unit,kind,address");
end
final if (address_trace_fd) $fclose(address_trace_fd);

for (genvar b = 0; b < B; b++) begin : gen_address_trace_b
    for (genvar u = 0; u < U; u++) begin : gen_address_trace_u
        always @(posedge clk) if (!rst && address_trace_fd) begin
            if (dut.gen_block[b].inst_cu.inst_energy_scheduler.instrmem_en[u])
                $fdisplay(address_trace_fd, "%0d,%0d,%0d,%0d,%0d,I,%0d", cycle, cycle, sweep_count, b, u,
                          dut.gen_block[b].inst_cu.inst_energy_scheduler.instrmem_addr[u]);
            if (dut.gen_block[b].inst_cu.energy_req_datamem_rd[u])
                $fdisplay(address_trace_fd, "%0d,%0d,%0d,%0d,%0d,D,%0d", cycle, cycle, sweep_count, b, u,
                          dut.gen_block[b].inst_cu.energy_req_datamem_addr[u]);
        end
    end
end

for (genvar b = 0; b < B; b++) begin
    for (genvar bank = 0; bank < LLMEM_SUB_NUM; bank++) begin
        final $writememh($sformatf("llmem_block%0d_submem%0d.hex", b, bank),
            dut.gen_block[b].inst_cu.inst_label_mem.gen_sub_llmem[bank].inst_ram_model.mem);
    end
end
`ifndef FIRST_READ_MC
for (genvar bank = 0; bank < GLMEM_SUB_NUM; bank++) begin
    final $writememh($sformatf("glmem_submem%0d.hex", bank),
        dut.inst_glmem.gen_sub_glmem[bank].inst_ram_model.mem);
end
`endif
endmodule
