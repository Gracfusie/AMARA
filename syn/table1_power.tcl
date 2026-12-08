set target_library $::env(GGG_TARGET_LIBRARY)
set link_library "* $target_library"
if {[catch {
    read_ddc mapped.ddc
    if {![link]} {error "link failed"}
    set_zero_interconnect_delay_mode true
    report_power -hierarchy -levels 1 -nosplit > component-power.rpt
} msg]} {puts stderr $msg; exit 1}
exit
