//--------------------------- include header ---------------------------//
src/include/instr_spec.svh
src/include/width_spec.svh

//--------------------------- Macro source ---------------------------//
src/macro/ram_model.sv
src/macro/dual_ram_model.sv
src/macro/fpga_sp_bram.sv
src/macro/fpga_tdp_bram.sv
//--------------------------- inter module ---------------------------//
src/inter/binary_decoder.sv
src/inter/cross_talk.sv
src/inter/mux.sv
src/inter/mux_onehot.sv

src/inter/fifo_controller.sv
src/inter/global_sort.sv
src/inter/round_robin_arbiter.sv

//--------------------------- memory wrapper ---------------------------//
src/memory/data_mem_ctrl.sv
src/memory/glmem_crossbar.sv
src/memory/first_read_multicast.sv
src/memory/llmem_crossbar.sv

//--------------------------- scheduler ---------------------------//
src/scheduler/energy_scheduler.sv
src/scheduler/top_scheduler.sv

//--------------------------- energy ---------------------------//
src/energy/smooth_unit.sv
src/energy/ctrl_pipeline.sv
src/energy/energy_accum_n.sv
src/energy/energy_buffer_c.sv
src/energy/energy_buffer_n.sv
src/energy/fetch_mem_c.sv
src/energy/process_op_c.sv
src/energy/process_op_n.sv
src/energy/read_data_c.sv
src/energy/read_data_n.sv
src/energy/variable_unit.sv
src/energy/variable_block.sv

//--------------------------- gumbel sampler ---------------------------//
src/sampler/gumbel/gumbel_random_generator.sv
src/sampler/gumbel/dnlog_lut.sv
src/sampler/gumbel/doubleneglog.sv
src/sampler/gumbel/stacked_comparator.sv
src/sampler/gumbel/energy_mixer.sv
src/sampler/gumbel/m_idx_processor.sv
src/sampler/gumbel/sampler_ctrl_pipe.sv
src/sampler/gumbel/gumbel_sampler.sv

src/GGG_top.sv
src/GGG_fpga_top.sv
