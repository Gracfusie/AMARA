# Generate the data behind Figures 1 and 10–16

Run these commands at the artifact root after installing `requirements.txt`. The AMARA simulations read the Verilog sources listed in `src/filelist.f` and compile new memory images with `compiler/bin/amara-compile`. Inputs include GGIR files or graph edge lists. Each run records its compiler checksum, source RTL checksum, configuration and completed sweeps.

## Run Figures 10–16 from the artifact root

```bash
bash script/collect.sh --simulation-only --jobs 12
python script/tools.pyz verify_current
bash script/plot.sh --source fresh
```

The simulation-only workflow runs ten sweeps per configuration for Figs. 10, 12, 14, 15 and 16. Fig. 10 models the steady window from sweeps 2–10. The collector audits the raw measurements in `run/measurements/` and assembles the figure tables in `run/csv/`. The derived ratios use the archived software and external CV32E40P/AIA measurements. Fig. 14 records whether the current AMARA mapping and initial labels match the fixed CV32E40P firmware inputs. Compiler-derived fields for the simulated images are available in the raw reports. Use `bash script/plot.sh --source archived` to draw the bundled results from `out/csv/`.

Without `--simulation-only`, the default selection is Figs. 10, 11, 12, 14, 15 and 16. Fig. 14 uses archived external accelerator measurements by default. Pass `--aia-build` to measure them. The default Fig. 11/12 software baselines come from archived Numba measurements, the JAX timing workbook and archived MLIR GPU dispatch times. Fig. 13 is a separate software-trajectory experiment with its own rate calibration. Select it explicitly and pass `--trajectory-device` to collect it.

`script/tools.pyz` bundles the experiment commands and extracts sources for subprocesses under `run/tool-cache/`. Run `bash script/collect.sh --help` and `bash script/plot.sh --help` for the two entry points.

For fresh synthesis, software baselines, Fig. 13 trajectories and Fig. 14 external comparisons, set `GGG_TARGET_LIBRARY` to a licensed standard-cell database, install the CPU/GPU dependencies below, and use a prebuilt AIA simulator.

```bash
bash script/collect.sh --out run/live \
  --figures 10 11 12 13 14 15 16 \
  --synthesize --measure-baselines --trajectory-device cuda \
  --aia-build "$AIA_BUILD" --tool-dir "$LLVM_SPIRV_BIN" --libdevice "$LIBDEVICE_BC"
bash script/plot.sh --source fresh --run-dir run/live
```

The options can also be used independently. Synthesis writes 32-block ASIC logic reports to `run/live/synthesis`. It preserves SRAM instances for separate memory estimates. Fresh wall-clock timings vary with the execution environment.

Use `python script/tools.pyz generate_fig_data FIGURE STAGE` to run individual stages. Omitting the stage runs the measurements and collects the CSVs. The default scope is all workloads for that figure. A single `--case Water` or scheduling `--point 15a:G6:4:broadcast` adds a suffix to the component name in `run/csv/`. The plotting scripts load the full-scope filenames.

| Figure | Available stages before `collect` | What runs |
|---|---|---|
| 10 | `compile`, `simulate` | Instrumented AMARA, ten sweeps per workload, then external-memory replay. The launcher retains full precision for the 150 ns spill bars. |
| 11 | `compile`, `cpu`, `gpu` | Wall-clock time for `compiler/bin/amara-compile`, plus the Numba CPU, Numba CUDA and THRML/JAX GPU compile times. |
| 12 | `compile`, `simulate`, `cpu`, `gpu` | Native compiler, current AMARA RTL, and Numba CPU/CUDA, JAX and MLIR GPU throughput. Supply the two tool paths below for a live GPU run. |
| 13 | `compile`, `simulate` | Build and run the trajectory collectors, then compute ESS and success intervals. The device defaults to CUDA (`sm_120`). Use `--device cpu` for the OpenMP implementation. |
| 14 | `compile`, `simulate` | Current AMARA simulations for the 11 CV workloads and both four-block mapping policies for the six AIA workloads. Pass `--aia-build PATH` for the additional CV32E40P and AIA baseline runs and the comparison figure. Use the same option for `collect`. |
| 15 | `compile`, `simulate` | Graph conversion, mapping, routed memory images and RTL for the 45 scheduling and 162 sensitivity points. |
| 16 | `compile`, `simulate` | Graph conversion, mapping and RTL for 30 G22 points covering baseline and broadcast with three coloring policies. |

For example, these commands compile once, run the full Fig. 10 simulation with the resulting binary, assemble the CSVs and draw the PDF.

```bash
python script/tools.pyz generate_fig_data 10 compile
python script/tools.pyz generate_fig_data 10 simulate
python script/tools.pyz generate_fig_data 10 collect
bash script/plot.sh --source fresh --figures 10
```

The defaults for the single-figure command are `run/build` for the build cache and `run/measurements` for raw stages. Use a shared `--build-dir` for separate invocations and a new measurement directory under `run/` to repeat measurements. Reusing the same path resumes stages with the same compiler, RTL and tool sources. A changed source checksum requires a fresh measurement before collection. Keep the same absolute path across stages of one run. Compilation time in Fig. 11 is itself a measurement.

When Fig. 10 has completed its AMARA measurements in the same `--out` directory, Fig. 14 checks those sweep records and log checksums before reusing them. Run Fig. 10 first to share the results. A fresh Fig. 14 run starts its own AMARA measurement if no compatible result covers the requested workloads.

```bash
python script/tools.pyz generate_fig_data 11 cpu
python script/tools.pyz generate_fig_data 12 gpu --tool-dir "$LLVM_SPIRV_BIN" --libdevice "$LIBDEVICE_BC"
python script/tools.pyz generate_fig_data 13 all --device cpu --case uf100
python script/tools.pyz generate_fig_data 15 all --point 15a:G6:4:balance
```

Use Python 3.12 and the dependencies in `requirements.txt` for the RTL and analysis stages. The timing-enabled Verilator builds for Figs. 10 and 14 need a compiler with C++20 coroutine support. Set `CXX` to the desired compiler and put its tools on `PATH`. Live software stages additionally need the Numba CPU or NVIDIA CUDA environments described below. Fig. 12 uses workload-specific replicated JAX chain counts unless `--jax-chains` is supplied. The original workbook omits this chain count.

For the rebuttal's archived software timings, pass `--paper-software` to `all` or `collect` for Figs. 11 and 12. Fig. 11 combines them with native AMARA timing, and Fig. 12 combines them with measured RTL throughput. For Fig. 13, `--archived-traces` recomputes statistics from the bundled trajectories. Run `python script/tools.pyz verify_current` to verify the compiler and RTL identities, completed sweep sequences and simulation log checksums. The separate `generate/verify` command compares historical tables to paper references. The [plotting notes](PLOTTING.md) give the font and rendering environments.

## Extract archived CPU and GPU baselines

```bash
python script/tools.pyz generate/endpoints \
  --paper-sources --baseline-only --out run/baselines
```

The command writes software compilation times in seconds to `run/baselines/fig11/fig11.csv`. It writes software throughput in MSps to `run/baselines/fig12/throughput_rendering.csv` and the one- and 1,024-chain MCMC-IR GPU breakdown to `run/baselines/fig12/throughput_mlir_chains.csv`. The command uses Python and the bundled records. Fig. 11 collection joins the extracted timings to native AMARA timing. Both Fig. 12 collection modes that use archived baselines join the extracted software rates to measured AMARA throughput.

The extractor reads the December Numba single-chain measurements and replicated Water endpoints from `out/baseline-record/autodl-1207/`, the other replicated Numba rates from `app/inputs/fig12/throughput_rendering.csv`, the THRML/JAX times and rates from `app/inputs/workbooks/fixed_benchmark.xlsx`, and the MCMC-IR dispatch times from `app/inputs/generation/software-sources.zip`. The [baseline records](../out/baseline-record/README.md) describe the archived runs. The revision summary in `app/inputs/numba-revision/measurements.csv` lists the original and revised Numba values, units, chain counts and model hashes. Figure 1 incorporates two new G1 rates that preserve the plotted GSet bin medians.

## Representative run

```bash
python script/tools.pyz generate/quick --out check --jobs 4
```

This checks the G1 hardware point, Water throughput and the ten-sweep Water DRAM model, the G6 four-block scheduling point, and Water's native compiler time.

The following table records the earlier paper reproduction and its validation windows.

| Figure and generated tables | Source experiment and measurement unit | What was checked |
|---|---|---|
| 1, `data.csv` | July GSet 32-block compact RTL and 54 images, July GPU measurements, workbook cells, MRF CUDA observations and two literature sources. Hardware uses steady sweeps 3–20. Software uses variable updates per second. The x-axis counts factor evaluations and includes replication. | All 197 records agree with the paper. Fresh G1 and G6 runs gave 1,390 and 1,906 cycles/sweep (575.539568 and 419.727177 MSps). The eight MRF medians and ranges use nine observations per size. |
| 10, `replays.csv`, `spill150.csv` | The `external_current` address probes and compiled image produce 100 RTL sweeps. The original replay model consumes those addresses. The steady interval is sweeps 11–100. | Water and uf100 each matched their complete address-stream SHA-256 and all five primary configurations. At 1,024 entries uf100 took 962 cycles/sweep with zero spill traffic. The secondary 150 ns result is 193.5% added time. |
| 11, `fig-11-compile-times.csv` | Native AMARA compiler wall time, Numba CPU/GPU cold JIT, and the THRML/JAX compile probe. | The golden AMARA column uses the median of five native AutoDL runs for each of the 11 inputs. The three software columns use their archived timings. |
| 12, `throughput_speedups.csv`, `throughput_rendering.csv`, `throughput_mlir_chains.csv` | Selected rebuttal RTL, original software timing workbook and 22 MLIR graph-dispatch timing records. A separate measurement path runs the original Numba, THRML/JAX and MLIR backends on GGIR. | All 110 RTL sweep completions matched. With the paper software timings, all 11 speedup, 44 rendering and 11 MLIR rows matched. Fresh Water Numba CPU gave 1.141014 MSps sequential and 0.161005 MSps chromatic. Paper values are 4.387002 and 0.246518 MSps. |
| 13, `ess.csv`, `success.csv` | All 45 trajectory experiments, including 200- and 1,000-sweep runs, plus the amended success thresholds. Replay performs the original split-chain analysis, 200 chain-bootstrap draws and Wilson intervals. | All 40 ESS and 192 success rows matched, including interval limits. The CPU collector independently regenerated all nine uf100 experiments. All observations and terminal states matched, including 128 chains of 871,311 sweeps at the matched-time budget. The resulting eight ESS rows and 32 success rows agreed in every column. |
| 14, `matched_performance.csv` and `cores/*.csv` | The original specialized CV32E40P firmware and RTL, host-side factor checker, and version-matched AMARA RTL. Steady time covers sweeps 2–10. | Both RTLs were run on Water. CV32E40P gave 3,043.333333 cycles/sweep, AMARA 388. All 16 core rows and 74,818 exhaustive factor-score checks passed. A second fresh run on uf100 reproduced 3,935.444444 CV32E40P and 962 AMARA cycles/sweep and matched all 16 core rows. |
| 14, `comparison.csv`, `aia_matched.csv`, `instruction_breakdown.csv` | Native/tuned AIA program timing and completion logs, paired four-block AMARA sweep logs, every in-window tuned instruction PC and 96 per-core debug images. Source-line classification uses DWARF and checks sampler instruction counts against hardware completions. | All six rows in each table matched. In the original workspace fresh Water native and tuned runs took 179,871 and 185,909 cycles for ten sweeps. The tuned run retired 688,600 instructions over 320 updates. Both paired AMARA mappings were also simulated anew in Verilator (352.1/364.1 cycles per sweep for balance/METIS). |

The Fig. 16 suite compiles and simulates 30 G22 configurations. Use `python script/tools.pyz scheduling --suite paper16 --out g22` to measure the same cases separately. They cover baseline and broadcast with decoupled, aware and aware-iterative coloring. Fig. 15 uses the current 21-bit direct format for the wide-address cases. Both instruction widths are built from the same RTL tree.

## Collect individual points or full tables

```bash
python script/tools.pyz generate/intro_rtl --case G1 --out run/g1
python script/tools.pyz generate/introduction --rtl-rates run/g1/rates.csv --out run/intro
python script/tools.pyz generate/external --case water --out run/dram
python script/tools.pyz generate/cv32 --case water --amara-run run/dram --out run/cv
python script/tools.pyz generate/aia --out run/aia
python script/tools.pyz generate/quality --out run/quality
python script/tools.pyz throughput --case all --out run/rtl
python script/tools.pyz generate/endpoints --paper-sources \
  --throughput run/rtl/throughput.csv --out run/paper
python script/tools.pyz generate/verify run/intro run/dram run/cv run/aia run/quality run/paper
bash script/plot.sh --source archived --figures 12
```

The GSet RTL run writes a standalone `fig1/data.csv` for its measured points using the original graph edge count and its measured sweeps. The introduction assembler accepts one or more `--rtl-rates` files and incorporates their points into the 197-row paper panel. Use `--case all` for the GSet RTL, external-memory and CV32E40P matrices. The DRAM suite saves raw addresses and both latency results for overflowing workloads. Queen13 can take much longer than Water. Use `--rtl-only` on the external experiment when collecting only the AMARA denominator for CV32E40P. The CV collector can also acquire its denominator itself. Use `verify.py --full RUN` to require every paper row in each supplied table. By default the verifier compares all columns by their experimental keys with relative tolerance 1e-11 and absolute tolerance 1e-12. Build/run log hashes identify each run and can change with tool banners or paths. The verifier checks their format and compares the underlying counters and trace/model hashes. For a new Fig. 1 observation it also allows the measurement attribution to change.

The full Fig. 14 workflow starts with `bash script/collect.sh --figures 14 --aia-build PATH`. It simulates the specialized CV32E40P firmware and captures native and tuned AIA runs. The CV table reports whether placement, colors and initial labels actually match the freshly compiled AMARA images. The independent AMARA controls also run by themselves using the commands below.

```bash
python script/tools.pyz generate/aia_amara --case water --out water-amara
python script/tools.pyz generate/aia --case water --native-log "$NATIVE_LOG" \
  --tuned-run "$TUNED_RUN" --amara-run water-amara --out water-paired
python script/tools.pyz generate/verify water-paired
```

### Collect AIA retirement events with Verilator

The optional capture builds the 16-core baseline from the upstream AIA RTL. Obtain the pinned checkout once, then build it in a separate directory. The builder verifies 714 inputs by SHA-256, including the memory initialization files. The artifact contains the native and tuned instruction/data images for all six workloads and their testbench. Before measurement, the testbench loads the same per-core memories and enables fetch on all 16 cores. The testbench records the later of program completion and the final sampler update. Each run names its completion signal in `measurement.json`. The historical benchmark watched two transitions of pad 92. The firmware also writes 1 followed by 0 to the SoC register at 0x1a104004. If the pad does not close the window, the capture reports the firmware-register window explicitly, and the CSV comparison still applies the published numerical criteria. Each run uses ten sweeps, writes one event stream per core, and checks the update counts, terminal label ranges and agreement among the sixteen replicas. Keep the checkout and build directory while running the experiments. Building the baseline requires a C++20 compiler with coroutine support. Large AIA builds and full-text event streams need additional disk space.

```bash
git clone https://github.com/KULeuven-MICAS/aia_chip.git aia-chip
git -C aia-chip checkout --detach b348cd2a0b4b7cb9d584d27dcf94d7723a42bba8
python script/tools.pyz generate/aia_capture build --rtl-root aia-chip --jobs 4 --out aia-build
python script/tools.pyz generate/aia_capture run --build aia-build --case water --policy native --out water-native
python script/tools.pyz generate/aia_capture run --build aia-build --case water --policy tuned --out water-tuned
python script/tools.pyz generate/aia_amara --case water --out paired-amara
python script/tools.pyz generate/aia --case water --native-log water-native/rtl.log --tuned-run water-tuned \
  --amara-run paired-amara --out water-csv
python script/tools.pyz generate/verify --aia-events water-csv
```

On Water, Verilator completed 320 updates per policy. Both runs used the pad-92 signal. Native took 179,971 cycles (source run 179,871) and tuned took 185,990 (source run 185,909). The new windows include 16 and 13 additional retirement events respectively. For every core, each event in the source window matched the fresh PC, instruction word and time relative to program start. With the default window the tuned profile has 688,613 instructions and the paired AMARA ratio is 52.823062× (paper 688,600 and 52.800057×). The strict verifier reports these timing and profile differences.

To reproduce the instruction breakdown at the original observation duration, repeat `aia.py` with `--profile-window paper` and a new output directory. It decodes the fresh events up to the duration in the source log. All 16 ordered streams and every instruction-breakdown column then match. Both timing CSVs still report the fresh simulation cycles. Differences remain visible in `verify.py --aia-events`.

For the complete three AIA tables, collect the two policies into `captures/CASE/native` and `captures/CASE/tuned` for each of `queen13 uf100 uf250 alarm water andes`. Use `aia_amara.py --case all --out all-amara`, then `aia.py --captures captures --amara-run all-amara --out all-aia`. The assembler requires a complete run for each requested workload.

## Software timing and GPU collection

On x86-64 Linux, `requirements.txt` installs Numba and THRML/JAX with the CUDA 12 backend. On a Linux NVIDIA host, check that both JAX and Numba can access the GPU before measuring the baselines.

```bash
python -m pip install -r requirements.txt
python -c 'import jax; from numba import cuda; assert jax.default_backend() == "gpu" and cuda.is_available(); print(jax.devices())'
```

The reference versions are Numba 0.65.0, JAX 0.6.2, Equinox 0.12.2 and THRML 0.1.4. Use the host NVIDIA driver and CUDA toolkit for device access and for the Numba CUDA, MLIR and trajectory collectors. The evaluation used CUDA 12.8.

```bash
python script/tools.pyz generate/benchmarks --backend amara --case Water --out compile
python script/tools.pyz generate/benchmarks --backend numba-cpu --case Water --out cpu
python script/tools.pyz generate/endpoints --figure 11 --case Water --partial-compile \
  --measurements compile/measurements.csv cpu/measurements.csv --out local
```

For Fig. 11 a missing timing stays empty in an explicitly requested partial table. For full tables the assembler requires each requested backend and validates the GGIR hash. The native AMARA measurement uses the `ae` profile, selective coloring, seed 233, legacy label memory and the matching single-chain block count from Fig. 12. It measures GGIR-to-image wall time in a fresh process and output directory, takes the median of five trials after one warm-up, and records the config and compiler hashes. An alternative config can be supplied to `generate/benchmarks` with `--compiler-config`. Numba uses the recovered `run_throughput_3modes.py`, a fresh process and cache for each workload, 100 warm-up sweeps, 700 measured sweeps and three repetitions. The paper workbook omits the historical AMARA configuration and complete host/JIT setup. The local Numba CPU check used Numba 0.64.0 and four threads.

The earlier uf100 Python-backend and Numba CPU measurements were 0.125835 s and 3.645997 s (paper 0.0688 s and 2.3864 s). The measured sequential and chromatic rates were 1.205109 and 0.298209 MSps (paper 3.696527 and 0.373505). A separate two-chain Water run measured 0.258710 MSps. The paper used 8,192 chains for its replicated CPU endpoint. That run did not return a measurement on this host.

For the GPU software endpoints use a physical NVIDIA GPU with working Numba CUDA and THRML/JAX CUDA environments, as appropriate. The July matrix used an RTX 5090, Numba 0.65.0 and NumPy 2.4.4. The MLIR runner uses the CUDA driver, CUDA headers, libdevice, LLVM/MLIR 21 with NVPTX, and SPIR-V Tools. The paper GPU target is `sm_120`. For a different supported target pass `--chip` and `--ptx-features`. The CPU-only check of the MLIR frontend emitted the Water model and its NVVM/SPIR-V kernels.

```bash
python script/tools.pyz generate/benchmarks --backend numba-cpu --case Water --endpoint all --out cpu-all
python script/tools.pyz generate/benchmarks --backend numba-gpu --case Water --endpoint all --out gpu
python script/tools.pyz generate/benchmarks --backend jax --case Water --endpoint all --out jax
python script/tools.pyz generate/benchmarks --backend mlir --case Water --endpoint all \
  --tool-dir "$LLVM_SPIRV_BIN" --libdevice "$LIBDEVICE_BC" --out mlir
python script/tools.pyz generate/endpoints --case Water --throughput rtl/throughput.csv --measurements \
  compile/measurements.csv cpu-all/measurements.csv gpu/measurements.csv \
  jax/measurements.csv mlir/measurements.csv --out new-endpoints
```

To produce only the measured CPU rendering row, pass `--figure 12 --case Water --family Numba_CPU --measurements cpu-all/measurements.csv` and an output directory to `endpoints.py`. Independent speedups require the complete set of baselines. Numba replication counts are workload-specific and recorded in `generate/protocol.json`. MLIR measures 1 and 1,024 chains. Omit `--chains` to use the reproduction settings (32,768 chains for Alarm, Water and Andes, selected from a new scan against the paper results). The workbook gives the replicated JAX throughput without its chain count. The separately dated July JAX matrix used 1,024 chains. Its settings establish a repeatable alternative experiment, while the exact setting behind the workbook is unresolved. Each new collector writes its observed chain count. Fig. 12 single-chain AMARA uses 1 GHz and the measured tenth sweep cycle divided by ten. The aggregate extrapolates by 32 divided by the active block count.

For Fig. 1 the GPU collector accepts G1–G54 and the original suite workloads. Use `--backend numba-gpu --case G1 --endpoint all --chains 1024`; pass the resulting `measurements.csv` to `introduction.py --gpu-rates FILE --gpu-name MODEL`. The other points retain their source attribution. The seven non-GSet AMARA points trace to the earlier workbook's column L. The eight MRF GPU points trace to the 30-sweep measurements of `imageSeg_cuda.cu` (source SHA-256 `80f97aa09a2ee238a3efca15cdb13e02d8c2b4fafd6e43908ddb6d164357c05a`). The original AutoDL project and baseline image are needed to retime this kernel. To ingest new timing observations, pass a CSV with width, height, sweeps, elapsed_seconds, source_sha256 and gpu to `introduction.py --mrf-observations FILE`. Supply nine 30-sweep CUDA-event intervals per resolution after one discarded process warm-up. The BigLittleMCA and sIM points use the literature and their original units as documented in each generated row.

To resample Fig. 13, install a CUDA toolkit (`nvcc` 12.8.93 on the paper platform) and run the following. Repeating with `--case all` recollects all 45 raw arrays. The collector checks the model hash and compares trajectory and terminal states to the original arrays. The CPU analysis accepts only the supplied trajectories when `--traces` is specified. The per-second columns and equal-time budgets still use the paper's calibrated rate for the matched quality mapping.

```bash
python script/tools.pyz cuda_quality --case G22 --out sampled
python script/tools.pyz generate/quality --case G22 --traces sampled --out sampled-analysis
python script/tools.pyz generate/verify sampled-analysis
```

The optional CPU collector uses the selected original CUDA source's update function, Philox4x32-10 streams indexed by chain and variable, and the original color phases. Each host worker advances independent chains. The output contains the same integer observables and endpoint states. Use `--device cpu` in the collector command for a CPU-only experiment. Its runtime is a property of the host implementation. Very large matched-time budgets can be expensive on a CPU. The following generates one published uf100 success point and compares the raw observations.

```bash
python script/tools.pyz cuda_quality --device cpu --jobs 4 --experiment uf100_GPU_same10000 --out uf100-samples
python script/tools.pyz generate/quality --experiment uf100_GPU_same10000 --traces uf100-samples --out uf100-analysis
python script/tools.pyz generate/verify uf100-analysis
```
