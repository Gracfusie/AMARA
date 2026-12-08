# AMARA

For the HPCA 2027 Artifact Evaluation, start with the [reviewer guide](docs/README.md).

From the artifact root, run `python script/tools.pyz run_experiments --out review --jobs 12` to compile and simulate with the current AMARA sources. Full figure stages write CSVs to `out/csv/` and PDFs to `review/figures/`. Use `python script/tools.pyz verify_current --out review` to audit the simulated inputs and sweeps. Use `python script/tools.pyz generate_fig_data N` to run one figure. The [measurement guide](docs/GENERATING.md#run-figures-1016-from-the-artifact-root) lists the per-figure stages, tool requirements and build reuse examples.

The seven `script/plot_fig_*.py` scripts read `out/csv/`, which ships with the golden tables from the AutoDL run. The experiment tools share one entry point, `script/tools.pyz`. See the [plotting guide](docs/PLOTTING.md).
The AE simulation runs through `sim/run_verilator.py` using `sim/ae_tb.sv` and `sim/ae_main.cpp`.

For example, run the Figure 1 plotting script from the artifact root after installing the Python dependencies:

```bash
python script/tools.pyz plot_fig1
```

It reads the [revised measurements](app/inputs/numba-revision/fig1/data.csv) and writes `output/figure1.pdf` and `output/figure1.png`. Use `--data` to plot a newly generated CSV.

**AMARA (Architecture for Markovian and Randomized Algorithms)** contains the
GGIR compiler, RTL, simulation environment, software sampler, and synthesis
scripts for a general-purpose accelerator architecture for Gibbs sampling and
related Markovian randomized algorithms.

The commands below assume Linux, Bash, GNU Make, a C++17 compiler, and Python
3.12. RTL simulation uses Verilator 5, and synthesis uses Synopsys Design
Compiler. The EDA tools and technology libraries are not included.

RTL headers and memory primitives live in `src/include/` and `src/macro/`. Compiler defaults and case-specific settings live in `compiler/config/`. Lookup-table and mesh preparation utilities run through `script/tools.pyz`.

## Environment

```bash
python3 -m venv ggvenv
source ggvenv/bin/activate
python3 -m pip install -r software/requirements.txt
```

All commands in the following sections start at the repository root unless a
different directory is shown.

## Generate IR

Generate GGIR for the bundled ASIA Bayesian network:

```bash
make front_end APP_TYPE=bn APP=1_small_net_asia
```

The generated IR is
`compiler/frontend_gen/bn_1_small_net_asia.ggir`. The GGIR contains its factor
data inline.

## Generate machine code

Run the Python backend and convert its outputs to RTL-loadable HEX files:

```bash
make back_end_p APP_TYPE=bn APP=1_small_net_asia
```

Backend metadata and memory images are written under
`compiler/backend_gen/bn_1_small_net_asia/`; HEX files are written under
`sim/hex/bn_1_small_net_asia/`. Compiler mapping options are configured in
`compiler/config/gen_mci_config.txt`.

The machine-code configuration and RTL label-memory mode must match. The
baseline flow uses 8-bit local-label entries:

```bash
make back_end_p APP_TYPE=bn APP=1_small_net_asia \
  GEN_MCI_CONFIG="$PWD/compiler/config/gen_mci_config.txt"
```

For the 38-bit read-once label-memory organization, generate the backend with
`compiler/config/gen_mci_new_lmem_config.txt` and run the matching compiled images with `--memory compact`:

```bash
make back_end_p APP_TYPE=bn APP=1_small_net_asia \
  GEN_MCI_CONFIG="$PWD/compiler/config/gen_mci_new_lmem_config.txt"
```

## RTL simulation

Generate the IR and machine code, then run the compiled images with Verilator 5,
GNU Make and a C++17 compiler. From the repository root:

```bash
name=bn_1_small_net_asia
python3 sim/run_verilator.py --hex "sim/hex/$name" \
  --metadata "compiler/backend_gen/$name/metadata.tmp" \
  --memory baseline --out run-asia +MAX_SWEEPS=2 +SIM_CYCLES=500000
```

The output directory must be new. It contains the executable and final label
SRAM images. Each sweep prints its completion cycle. The simulation deadline
uses the historical SIM_CYCLES units (10 units per clock). Baseline uses ordinary
local labels and a global SRAM. Broadcast requires the matching 38-bit image
and compiled owner/subscriber routes. Its owner-publish controller sends updates
to local replicas, with four slots and a receive depth of four. Select the
mode together with the compiled inputs for each workload. The compact mode is
provided to inspect historical non-broadcast 38-bit images.

The sampler uses the simulator's uniform random stream. To replay recorded
stimulus, pass `+RNG_TRACE=/absolute/directory` with one `blockN.hex` per block.
Each line contains eight packed bytes (lane 0 in the low byte) for one
non-reset falling clock edge. Different random streams can produce different
assignments even with identical sweep timing. Use the compiler's
`label_init.tmp` to reconstruct the logical assignment from the final memories.

The equivalent Make target is `make verilator APP_NAME=bn_1_small_net_asia
AE_MEMORY=baseline AE_OUT=run-asia`. Pass run-time options in `AE_PLUSARGS`.
Use `baseline-wide` for the rebuttal's 21-bit legacy instruction images
(13-bit global address), and `baseline` for the public compiler's 20-bit
instruction images. These widths are part of the executable image format.

For the eleven Figure 12 workloads, use the RTL configurations and compiled images listed in the [reviewer guide](docs/README.md).

## Software simulation

The software sampler consumes the same generated GGIR:

```bash
cd software
python3 main.py \
  ../compiler/frontend_gen/bn_1_small_net_asia.ggir \
  configs/example_basic_sampling_seq.json
```

Sampler mode, iteration count, temperature schedule, seed, and output options
are controlled by the JSON configuration file.

## Synthesis

Point Design Compiler at a licensed Liberty `.db` standard-cell library, then
use the following scripts to reproduce the legacy FPGA-memory-wrapper configuration:

```bash
export GGG_TARGET_LIBRARY=/path/to/standard-cell-library.db
bash syn/run_ggg_top_b2_hier.sh
```

For the 32-block configuration, run:

```bash
bash syn/run_ggg_top_b32_hier.sh
```

Reports and generated netlists are placed under `syn/ggg_top_b2_build/` or
`syn/ggg_top_b32_build/`.

For the ASIC label-broadcast path, choose 2, 4, 8, 16 or 32 blocks and a new
build directory. The flow enables `AMARA_ASIC`, `SYNTHESIS`, `NEW_LMEM` and
`FIRST_READ_MC`, maps standard-cell logic and preserves the SRAM instances.
It checks the expected macro count before and after mapping. For example,

```bash
bash syn/run_label_memory_asic.sh 2 syn/broadcast_b2_build
bash syn/run_label_memory_asic.sh 32 syn/broadcast_b32_build
bash syn/run_label_memory_asic.sh 32 syn/broadcast_b32_elab_build --elaborate-only
```

The ASIC top accepts the CSR values and per-cycle uniform samples as inputs.
Load the memory images with reset asserted through the 75-bit `mem_load` port.
Each enabled rising clock edge programs one word. Bits [74], [73:70], [69:64],
[63:60], [59:54], [53:38] and [37:0] select enable, table, block, EU,
bank/lane, address and data. Table IDs 1–4 select data, instruction, local
label and DTT banks. For instructions the bank/lane field selects the EU.
Set `AMARA_MODE=compact` to map the main-tree 38-bit baseline on the same
constraints. Table ID 5 selects its global label bank.
IDs 6–8 select subscriber masks, owner phases and per-block reverse addresses.
For masks and phases the address is a global ID. The low bits select the
source bank. Deassert load before releasing reset. The SRAM simulation models
are enabled with `AMARA_SRAM_MODEL` together with the ASIC flow defines.
The DC estimates exclude SRAM macro delay, area and power.

Publication history uses resettable register words through 2,048 logical bits
per source bank. Larger banks use packed SRAM words, a resettable valid bit
per word and one physical read copy per EU miss lane. The flow counts every
copy. Set `AMARA_HISTORY_IMPL=register` or `sram` for a controlled comparison.
For standalone ASIC simulation, compile `syn/amara_asic_sram.sv` with the RTL
file list and match the defines printed by the synthesis run.

The [logic results](syn/reports/label_memory/logic-results.csv) give the DC
total cell area in library units, power in mW and setup slack in ns at a
1 ns clock period. Rows marked `elaborated` have passed front-end linking
and the SRAM inventory check. The [SRAM budget](syn/reports/label_memory/sram-summary.csv)
lists capacities at the RTL image depths, including independent read copies.
Table I budgets 512 KiB each for on-chip instruction and data buffers at B=32,
using the 1,024-entry configuration evaluated in Fig. 10. Its area column
scales the Table I area by capacity and excludes macro-specific port overhead.
