

dc:
	rm -rf $(syn_tcl)_build
	mkdir -p $(syn_tcl)_build
	cd $(syn_tcl)_build && \
	dc_shell-xg-t -f ../$(syn_tcl)_syn.tcl -x "set_app_var search_path $(ROOT_DIR)"

dc_params:
	rm -rf $(syn_tcl)_$(syn_p1)_$(syn_p2)_build
	mkdir -p $(syn_tcl)_$(syn_p1)_$(syn_p2)_build
	cd $(syn_tcl)_$(syn_p1)_$(syn_p2)_build && \
	dc_shell-xg-t -f ../$(syn_tcl)_syn.tcl -x "set_app_var search_path $(ROOT_DIR); set mem_num $(syn_p1); set unit_num $(syn_p2)"

# dc_energy:
# 	rm -rf energy_build
# 	mkdir -p energy_build
# 	cd energy_build && \
# 	dc_shell-xg-t -f ../energy_syn.tcl -x "set_app_var search_path $(ROOT_DIR)" set 