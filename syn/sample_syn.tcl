
#set log dir
set LOG_DIR "./log"
if {![file isdirectory $LOG_DIR]} {
    file mkdir $LOG_DIR
}

set RESULT_DIR "./result"
if {![file isdirectory $RESULT_DIR]} {
    file mkdir $RESULT_DIR
}

#set top module name
set MAIN_MODULE "gumbel_sampler"

#set clock period, unit: ns
set CLK_cycle 1

#set standard libraries
if {![info exists ::env(GGG_TARGET_LIBRARY)] || $::env(GGG_TARGET_LIBRARY) eq ""} {
    error "GGG_TARGET_LIBRARY must point to a licensed Liberty .db file"
}
set link_library $::env(GGG_TARGET_LIBRARY)
set target_library $::env(GGG_TARGET_LIBRARY)
# set link_library "gtech.db"
# set target_library "gtech.db"

# set_app_var search_path [concat [get_app_var search_path] [list \
#   ./src ./src/energy ./src/memory ./src/scheduler ./src/include ./src/macro ]]

# set_app_var search_path "../Grace-General-Gibbs"
# define_design_variable SYNTHESIS
# macro "SYNTHESIS" is already defined in DC
analyze -format sverilog { \
    src/sampler/gumbel/gumbel_sampler.sv \
		src/sampler/gumbel/sampler_ctrl_pipe.sv \
		src/sampler/gumbel/energy_mixer.sv \
		src/sampler/gumbel/m_idx_processor.sv \
		src/sampler/gumbel/stacked_comparator.sv \
}
# src/sampler/gumbel/doubleneglog.sv \
# src/sampler/gumbel/dnlog_lut.sv \
# src/sampler/gumbel/sub_comparator.sv \
# src/sampler/gumbel/energy_mixer.sv \
#read your verilog in:
# read_file -format verilog "./program_counter.v"

elaborate $MAIN_MODULE
current_design $MAIN_MODULE
link > "$LOG_DIR/link.rpt"
check_design > "$LOG_DIR/check_design.rpt"

# uniquify

set_wire_load_model -name ZeroWireload
set_max_area 0
set_fix_multiple_port_nets -outputs -feedthroughs -buffer_constants

set output_ports [all_outputs]
if {[sizeof_collection $output_ports] > 0} {
    set_load 0.1 $output_ports
}
set_max_transition      0.2 [current_design_name]
set_max_fanout          10.0 [current_design_name]
create_clock -name "sysclk" -period $CLK_cycle [get_ports clk]
set_clock_uncertainty   0.20 "sysclk"
set_fix_hold sysclk
set_ideal_network clk

compile -map_effort high

write_file -format ddc -hier -o $RESULT_DIR/WorkSpace.ddc

report_power > "$LOG_DIR/power.rpt"
report_area > "$LOG_DIR/area.rpt"
report_timing -max_paths 10 > "$LOG_DIR/timing.rpt"
write -hier -f verilog -output "${MAIN_MODULE}.vg"
write_sdf -version 2.1 "${MAIN_MODULE}_syn.sdf"

exit
