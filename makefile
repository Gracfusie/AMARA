file ?=
export ROOT_DIR := $(abspath .)

export APP_TYPE ?= bn
export APP ?= 1_small_net_asia

# export OPENCV_CFLAGS := $(shell pkg-config --cflags opencv4)
# export OPENCV_LIBS   := $(shell pkg-config --libs opencv4)

export CXX = g++
export PYTHON ?= python3
export CXXFLAGS = -g -std=c++17 -Wall -Wextra
CXXFLAGS += -Wno-unused-variable
CXXFLAGS += -Wno-unused-parameter

### ### ### ### ###
export syn_tcl ?=
export syn_p1 ?=
export syn_p2 ?=
.PHONY: dc dc_params

dc:
	$(MAKE) -C syn dc
dc_params:
	$(MAKE) -C syn dc_params

### ### ### ### ###

.PHONY: verilator
APP_NAME ?= $(APP_TYPE)_$(APP)
AE_MEMORY ?= baseline
AE_OUT ?= sim/result/$(APP_NAME)-verilator
AE_PLUSARGS ?= +MAX_SWEEPS=10
verilator:
	$(PYTHON) sim/run_verilator.py --hex "sim/hex/$(APP_NAME)" --metadata "compiler/backend_gen/$(APP_NAME)/metadata.tmp" --out "$(AE_OUT)" --memory "$(AE_MEMORY)" $(if $(UNIFORM_FILE),--uniform-file "$(UNIFORM_FILE)") $(AE_PLUSARGS)

### ### ### ### ###
# Parse and GGIR Generation
.PHONY: front_end front_end_batch_bn

front_end:
	$(MAKE) -C compiler ggir_gen

front_end_batch_bn:
	$(MAKE) -C compiler ggir_gen_batch_bn APP_TYPE=bn

# Compiler Make

.PHONY: back_end back_end_p back_end_batch_bn back_end_batch_bn_p
back_end:
	$(MAKE) -C compiler machinecode_gen

back_end_p:
	$(MAKE) -C compiler machinecode_gen_p

back_end_batch_bn:
	$(MAKE) -C compiler machinecode_gen_batch_bn APP_TYPE=bn

back_end_batch_bn_p:
	$(MAKE) -C compiler machinecode_gen_batch_bn_p APP_TYPE=bn


.PHONY: lint_file
lint_file: src/$(file).sv
	@if [ -z "$(file)" ]; then \
		echo "not specifying a file"; exit 1; fi
	verilator --lint-only -Isrc/inter -Isrc/energy -Isrc/macro src/include/instr_spec.svh src/$(file).sv $(INCLUDES)

.PHONY: clean
clean:
	rm -rf .stamp.*
	rm -rf obj_dir/top
