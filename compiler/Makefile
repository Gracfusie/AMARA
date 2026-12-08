PPL_BIF_FILE = $(ROOT_DIR)/app/$(APP_TYPE)/$(APP).bif
IR_DATA_BIN_FILE = frontend_gen/$(APP_TYPE)_$(APP)_data.bin
IR_GGIR_FILE = frontend_gen/$(APP_TYPE)_$(APP).ggir
MCI_DIR = backend_gen/$(APP_TYPE)_$(APP)
MCI_DIR_P = backend_gen/$(APP_TYPE)_$(APP)
HEX_OUT_DIR = ../sim/hex/$(APP_TYPE)_$(APP)
PYTHON ?= python3

PPL_BIF_DIR := $(ROOT_DIR)/app/$(APP_TYPE)
# FOUND_APPS_BN :=  $(basename $(notdir $(wildcard $(PPL_BIF_DIR)/*.bif)))
FOUND_APPS_BN :=  $(sort $(basename $(notdir $(wildcard $(PPL_BIF_DIR)/*.bif))))

### ### ### ### ###
# Front End: Parse and GGIR Generation
.PHONY: ggir_gen ggir_gen_batch_bn

PARSER_SRC_BN = frontend/parser/bn/bif_parser.h
PARSER_SRC_MRF_SM = frontend/parser/mrf_sm/image_parser.cpp \
	frontend/parser/mrf_sm/ImageProcess.cpp

GENERATOR_CSRC_BN = frontend/bn_gen_ir.cpp
GENERATOR_PSRC_BN = frontend/bn_gen_ir.py
GENERATOR_PSRC_MRF_SM = frontend/mrf_sm_small_scale_gen.py

GENERATOR_MRF_SM_DATA = frontend/parser/mrf_sm/image_parser_exe
GENERATOR_BN = frontend/bn_gen_ir_exe


ifeq ($(APP_TYPE), bn)
ggir_gen: $(GENERATOR_PSRC_BN) | frontend_gen
	$(PYTHON) $(GENERATOR_PSRC_BN) $(PPL_BIF_FILE) $(IR_GGIR_FILE)
else ifeq ($(APP_TYPE), mrf_sm)
ggir_gen: DATA_$(APP_TYPE) $(GENERATOR_PSRC_MRF_SM) | frontend_gen
	$(PYTHON) $(GENERATOR_PSRC_MRF_SM) frontend_gen/$(APP_TYPE)_$(APP).ggir
endif

ggir_gen_batch_bn:
	@touch frontend_gen
	@if [ -z "$(strip $(FOUND_APPS_BN))" ]; then \
	echo "No apps found for APP_TYPE=$(APP_TYPE)."; exit 1; \
	fi
	@set -e; for a in $(FOUND_APPS_BN); do \
	echo "== [GGIR] APP_TYPE=$(APP_TYPE) APP=$$a =="; \
	$(MAKE) ggir_gen APP_TYPE=$(APP_TYPE) APP=$$a; \
    done

frontend_gen:
	@[ -d frontend_gen ] || mkdir -p frontend_gen

$(GENERATOR_BN): $(GENERATOR_CSRC_BN) $(PARSER_SRC_BN)
	$(CXX) $(CXXFLAGS) -Ifrontend/parser/bn -o $@ $(GENERATOR_CSRC_BN)

DATA_MRF_SM: $(GENERATOR_MRF_SM_DATA) # <left pic> <right pic>
	./$(GENERATOR_MRF_SM_DATA) $(ROOT_DIR)/app/mrf_sm/$(APP)_left_image_resized.png $(ROOT_DIR)/app/mrf_sm/$(APP)_right_image_resized.png
	

$(GENERATOR_MRF_SM_DATA): $(PARSER_SRC_MRF_SM)
	$(CXX) $(CXXFLAGS) -Ifrontend/parser/mrf_sm -o $@ $(PARSER_SRC_MRF_SM) $(OPENCV_CFLAGS) $(OPENCV_LIBS)

### ### ### ### ###
# Back End: GGIR to Machine Code
# MCI: Machine Interface

GEN_MCI_SRC = backend/gen_mci.cpp
GEN_MCI_HDR = backend/mci_struct.h \
	backend/color_map.h \
	backend/generate.h \
	backend/ggir_parse.h
GEN_MCI_EXE = backend/gen_mci_exe
GEN_MCI_CONFIG = $(ROOT_DIR)/compiler/config/gen_mci_config.txt

.PHONY: machinecode_gen machinecode_gen_p

$(GEN_MCI_EXE): $(GEN_MCI_SRC) $(GEN_MCI_HDR)
	$(CXX) $(CXXFLAGS) -Ibackend -o $@ $(GEN_MCI_SRC)

machinecode_gen: $(GEN_MCI_EXE) $(IR_GGIR_FILE) | backend_gen
	@mkdir -p $(MCI_DIR)
	./$(GEN_MCI_EXE) $(IR_GGIR_FILE) $(IR_DATA_BIN_FILE) $(MCI_DIR) $(GEN_MCI_CONFIG)

machinecode_gen_p: $(IR_GGIR_FILE) | backend_gen
	@mkdir -p $(MCI_DIR_P)
	@mkdir -p $(HEX_OUT_DIR)
	$(PYTHON) -m backend.backend_p.gen_mci $(IR_GGIR_FILE) $(MCI_DIR_P) $(GEN_MCI_CONFIG) $(HEX_OUT_DIR)

backend_gen:
	@[ -d backend_gen ] || mkdir -p backend_gen

machinecode_gen_batch_bn: | backend_gen
	@touch backend_gen
	@if [ -z "$(strip $(FOUND_APPS_BN))" ]; then \
	echo "No apps found for APP_TYPE=$(APP_TYPE)."; exit 1; \
	fi
	@set -e; for a in $(FOUND_APPS_BN); do \
	echo "== [MCI] APP_TYPE=$(APP_TYPE) APP=$$a =="; \
	$(MAKE) machinecode_gen APP_TYPE=$(APP_TYPE) APP=$$a; \
	done

machinecode_gen_batch_bn_p: | backend_gen
	@touch backend_gen
	@if [ -z "$(strip $(FOUND_APPS_BN))" ]; then \
	echo "No apps found for APP_TYPE=$(APP_TYPE)."; exit 1; \
	fi
	@set -e; for a in $(FOUND_APPS_BN); do \
	echo "== [MCI_P] APP_TYPE=$(APP_TYPE) APP=$$a =="; \
	$(MAKE) machinecode_gen_p APP_TYPE=$(APP_TYPE) APP=$$a; \
	done
	
backend_clean:
	rm -rf $(GEN_MCI_EXE) backend_gen



# Use the prebuilt native backend, or set NATIVE_COMPILER to a local CMake build.
NATIVE_COMPILER ?= bin/amara-compile
NATIVE_PROFILE ?= ae
NATIVE_CONFIG ?= config/gen_mci_config.txt
NATIVE_OUT ?= backend_gen/$(APP_TYPE)_$(APP)_native
.PHONY: machinecode_gen_native
machinecode_gen_native: $(IR_GGIR_FILE) | backend_gen
	"$(NATIVE_COMPILER)" "$(IR_GGIR_FILE)" "$(NATIVE_CONFIG)" "$(NATIVE_PROFILE)" "$(NATIVE_OUT)"
