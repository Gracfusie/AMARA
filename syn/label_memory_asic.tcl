# Run from an empty build directory. AMARA_RTL_ROOT points at the artifact root.
proc amara_run {} {
    global target_library link_library
    set root $::env(AMARA_RTL_ROOT)
    set rtl $root
    if {[info exists ::env(AMARA_SOURCE_ROOT)]} {set rtl $::env(AMARA_SOURCE_ROOT)}
    set b $::env(AMARA_BLOCKS)
    if {$b ni {2 4 8 16 32}} {error "unsupported B=$b"}
    set banks [expr {min(16,2*$b)}]
    set target_library $::env(GGG_TARGET_LIBRARY)
    set link_library "* $target_library"
    set files [list $root/syn/amara_asic_sram.sv]
    set f [open $rtl/src/filelist.f]
    foreach entry [split [read $f] "\n"] {
        set entry [string trim $entry]
        if {![regexp {^(src|include|macro)/} $entry] || [string match "*fpga*" $entry] || [string match "*ram_model.sv" $entry]} {continue}
        lappend files $rtl/$entry
    }
    close $f
    set mode broadcast
    if {[info exists ::env(AMARA_MODE)]} {set mode $::env(AMARA_MODE)}
    if {$mode ni {compact broadcast}} {error "unsupported AMARA_MODE=$mode"}
    set defs {SYNTHESIS AMARA_ASIC NEW_LMEM}
    if {$mode eq "broadcast"} {lappend defs FIRST_READ_MC MC_SLOTS=4 MC_RXDEPTH=4}
    set aw 12
    if {[info exists ::env(AMARA_GLOBAL_WIDTH)]} {set aw $::env(AMARA_GLOBAL_WIDTH)}
    # Short multi-reader history banks use registers. Above 2 Kib/bank, the
    # SRAM footprint accounts for the publisher and one seen copy per miss lane.
    set large_history [expr {$mode eq "broadcast" && 2*(1<<$aw)/$banks>2048}]
    if {[info exists ::env(AMARA_HISTORY_IMPL)]} {
        switch $::env(AMARA_HISTORY_IMPL) {
            auto {}
            register {set large_history 0}
            sram {set large_history [expr {$mode eq "broadcast"}]}
            default {error "expected AMARA_HISTORY_IMPL=auto, register or sram"}
        }
    }
    if {$large_history} {lappend defs AMARA_SRAM_HISTORY}
    puts "AMARA_CONFIG mode=$mode blocks=$b source_banks=$banks defines=$defs"
    if {![analyze -format sverilog -define $defs $files]} {error "analyze failed"}
    if {![elaborate GGG_top -parameters "B=$b,GLMEM_SUB_NUM=$banks,GLMEM_ADDR_W=$aw"]} {error "elaborate failed"}
    if {![link]} {error "link failed"}
    create_clock -name sysclk -period 1 [get_ports clk]
    set_clock_uncertainty 0.20 [get_clocks sysclk]
    set_load 0.1 [all_outputs]
    set_zero_interconnect_delay_mode true
    set_dont_touch [get_designs {amara_sram_1r1w* amara_image_sram*}]
    set expected [expr {$mode eq "broadcast" ? $b*21+2*$banks : $b*20+$banks}]
    if {$large_history} {incr expected [expr {$banks*(1+4*$b)}]}
    proc count_macros {} {
        return [sizeof_collection [get_cells -hier -filter {ref_name =~ amara_sram_1r1w* || ref_name =~ amara_image_sram*}]]
    }
    set actual [count_macros]
    puts "AMARA_MEMORY_COUNT $actual expected $expected"
    if {$actual!=$expected} {error "incorrect memory inventory"}
    report_reference -hierarchy > references.rpt
    if {[info exists ::env(AMARA_ELAB_ONLY)] && $::env(AMARA_ELAB_ONLY) eq "1"} {return}
    set top [get_object_name [current_design]]
    # Map repeated compute blocks and resettable history once per unique
    # specialization, then preserve the mapped instances in the top-level run.
    foreach pattern {amara_history_bank* amara_sram_history_bank* variable_block_* gumbel_sampler_* gumbel_random_generator_* global_sort_*} {
        foreach_in_collection design [get_designs -quiet $pattern] {
            set name [get_object_name $design]
            current_design $name
            create_clock -name block_clk -period 1 [get_ports clk]
            set_clock_uncertainty 0.20 [get_clocks block_clk]
            if {![compile -map_effort medium]} {error "mapping $name failed"}
            set_dont_touch [get_designs $name]
        }
    }
    current_design $top
    if {![compile -map_effort medium]} {error "mapping failed"}
    if {[count_macros]!=$expected} {error "memory instance lost during mapping"}
    report_area > area.rpt
    report_area -hierarchy > area_hier.rpt
    report_power > power.rpt
    report_timing -max_paths 5 > timing.rpt
    check_design > check.rpt
    if {![write -format ddc -hierarchy -output mapped.ddc]} {error "DDC write failed"}
    puts "AMARA_MAPPED"
}
if {[catch {amara_run} msg]} {puts stderr $msg; exit 1}
exit
