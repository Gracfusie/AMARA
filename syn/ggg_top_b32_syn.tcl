# Synthesis script for GGG_top with B=32 and hierarchical reports

set LOG_DIR "./log"
if {![file isdirectory $LOG_DIR]} {
    file mkdir $LOG_DIR
}

set RESULT_DIR "./result"
if {![file isdirectory $RESULT_DIR]} {
    file mkdir $RESULT_DIR
}

set MAIN_MODULE "GGG_top"
set B_VALUE 32
set ELAB_MODULE "${MAIN_MODULE}_B${B_VALUE}"
set CLK_cycle 1

if {![info exists ::env(GGG_TARGET_LIBRARY)] || $::env(GGG_TARGET_LIBRARY) eq ""} {
    error "GGG_TARGET_LIBRARY must point to a licensed Liberty .db file"
}
set link_library $::env(GGG_TARGET_LIBRARY)
set target_library $::env(GGG_TARGET_LIBRARY)

# Keep this list aligned with src/filelist.f, excluding FPGA top and testbenches.
analyze -define {FPGA_WORKFLOW SYNTHESIS} -format sverilog { \
    src/include/instr_spec.svh \
    src/include/width_spec.svh \
    syn/memory_blackbox_for_dc.sv \
    src/inter/binary_decoder.sv \
    src/inter/cross_talk.sv \
    src/inter/mux.sv \
    src/inter/mux_onehot.sv \
    src/inter/fifo_controller.sv \
    src/inter/global_sort.sv \
    src/inter/round_robin_arbiter.sv \
    src/memory/data_mem_ctrl.sv \
    src/memory/glmem_crossbar.sv \
    src/memory/llmem_crossbar.sv \
    src/scheduler/energy_scheduler.sv \
    src/scheduler/top_scheduler.sv \
    src/energy/smooth_unit.sv \
    src/energy/ctrl_pipeline.sv \
    src/energy/energy_accum_n.sv \
    src/energy/energy_buffer_c.sv \
    src/energy/energy_buffer_n.sv \
    src/energy/fetch_mem_c.sv \
    src/energy/process_op_c.sv \
    src/energy/process_op_n.sv \
    src/energy/read_data_c.sv \
    src/energy/read_data_n.sv \
    src/energy/variable_unit.sv \
    src/energy/variable_block.sv \
    src/sampler/gumbel/gumbel_random_generator.sv \
    src/sampler/gumbel/dnlog_lut.sv \
    src/sampler/gumbel/doubleneglog.sv \
    src/sampler/gumbel/stacked_comparator.sv \
    src/sampler/gumbel/energy_mixer.sv \
    src/sampler/gumbel/m_idx_processor.sv \
    src/sampler/gumbel/sampler_ctrl_pipe.sv \
    src/sampler/gumbel/gumbel_sampler.sv \
    src/GGG_top.sv \
}

elaborate $MAIN_MODULE -parameters "B=$B_VALUE"
current_design $ELAB_MODULE
link > "$LOG_DIR/link.rpt"
check_design > "$LOG_DIR/check_design.rpt"

set_app_var auto_wire_load_selection false
set_zero_interconnect_delay_mode true
set_max_area 0
set_fix_multiple_port_nets -outputs -feedthroughs -buffer_constants

set output_ports [all_outputs]
if {[sizeof_collection $output_ports] > 0} {
    set_load 0.1 $output_ports
}
set_max_transition 0.2 [current_design_name]
set_max_fanout 10.0 [current_design_name]
create_clock -name "sysclk" -period $CLK_cycle [get_ports clk]
set_clock_uncertainty 0.20 "sysclk"
set_fix_hold sysclk
set_ideal_network clk

compile -map_effort high

write_file -format ddc -hier -o "$RESULT_DIR/WorkSpace.ddc"

report_area > "$LOG_DIR/area.rpt"
report_area -hierarchy > "$LOG_DIR/area_hier.rpt"
report_power > "$LOG_DIR/power.rpt"
report_power -hierarchy > "$LOG_DIR/power_hier.rpt"
report_timing -max_paths 10 > "$LOG_DIR/timing.rpt"

write -hier -f verilog -output "${MAIN_MODULE}_b${B_VALUE}.vg"
write_sdf -version 2.1 "${MAIN_MODULE}_b${B_VALUE}_syn.sdf"

exit
