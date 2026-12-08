# AMARA at HPCA 2027

This release accompanies *AMARA: Compiler-Driven Accelerator Architecture Design for Graphical Probabilistic Sampling*. Figure numbers follow the HPCA rebuttal manuscript. All commands below run from the extracted release root. The bundled inputs include workload models and the current AMARA RTL. The native compiler generates the memory images for each run.

Run `bash script/collect.sh --simulation-only --jobs 12` for the standalone ten-sweep AMARA workflow. Find raw measurements in `run/measurements/` and plot-ready tables in `run/csv/`. Run `bash script/plot.sh --source fresh` to draw those tables. Audit the source identities and sweep boundaries with `python script/tools.pyz verify_current`. The [measurement and verification guide](GENERATING.md) covers individual stages and fresh software measurements.

## Install and run

Use x86-64 Linux, Python 3.12 with venv and pip, Perl, GNU Make, a C++20 compiler with coroutine support, unzip and GNU coreutils. For one full default Figures 10–16 run, budget 4–8 CPU cores, 16 GiB of system RAM and 32 GiB of free disk. This planning estimate assumes one figure at a time, `--jobs 4`, and retained build cache and traces. Archived GPU measurements are included. Fresh GPU measurements require a CUDA-capable NVIDIA GPU; the evaluation used an RTX 5090. Verilator is available through the pinned Linux Python wheel. An explicit VERILATOR environment variable selects another installation. Install the packages once with internet access, then run the experiments offline.

~~~bash
unzip amara-hpca2027-ae.zip
cd amara-hpca2027-ae
sha256sum -c SHA256SUMS > /dev/null
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
~~~

The default requirements include Numba and THRML/JAX. For fresh GPU baseline measurements on the NVIDIA host, install `requirements-gpu.txt` to add the CUDA 12 JAX backend. The Numba CUDA and MLIR collectors use the host CUDA toolkit. See [software timing and GPU collection](GENERATING.md#software-timing-and-gpu-collection) for setup and checks.

Use a fresh output directory for each command. Results are written under the directory specified by --out. Preserve it to inspect output after a failure. A quick start on Water takes roughly a minute including compilation.

~~~bash
python script/tools.pyz throughput --case Water --out water
python script/tools.pyz throughput --case all --jobs 8 --out rtl
python script/tools.pyz scheduling --suite quick --jobs 8 --out sched
python script/tools.pyz figures --throughput rtl/throughput.csv --scheduling sched/measurements.csv --out figures
python script/tools.pyz external_memory --case all --out dram
~~~

The eleven Fig. 12 workloads used about eight minutes and 2.2 GiB of build output on a Xeon Platinum 8160. The scheduling command rebuilds the graph mappings and RTL for seven selected Fig. 15/16 points. For a single point or the full matrix, see below. Plotting precomputed measurements from your own run takes about a minute. Queen13 dominates the optional raw DRAM replay. Use --case water for a short replay.

## Recompile and simulate a scheduling point

From an extracted ZIP, the following command reads the G6 graph, generates GGIR, runs the matching backend and route generator, builds Verilator, and measures ten sweeps. Add --keep-build to retain the images, executable and label dumps. Each invocation uses a new output directory.

~~~bash
python script/tools.pyz scheduling --point 15a:G6:4:broadcast --jobs 8 --out g6
python script/tools.pyz plot_scheduling g6/measurements.csv --out g6-figures
~~~

The default quick suite covers the three G6 four-block schedules, G55 legacy and extended-address broadcast at 32 blocks, and two G22 broadcast coloring schedules at 16 blocks. To run additional points, use --list and pass their identifiers to --point. For full figures use --suite 15a (45 points), --suite 15b (162), --suite paper16 (30 plotted points), --suite 16 (45 including compact diagnostics), or --suite all (252). Each point is built independently and records its build/simulation log and compiler configuration. The CSV is finalized after all requested points pass. Completion cycles include startup. The steady_cycles column excludes the first sweep. The reader can inspect both windows.

Plots labeled “Selected measurements” show only points that actually ran. A complete run also produces fig15b_comparisons.csv when all Fig. 15(b) pairs are present. The all-figures command runs the quick scheduling suite if --scheduling is omitted.

### Rebuild the manuscript's Figure 16

Run the G22 baseline and corrected broadcast hardware with each coloring policy at 4, 8, 16, 32 and 64 blocks. The second command plots both panels from the 30 new measurements.

~~~bash
python script/tools.pyz scheduling --suite paper16 --jobs 4 --out g22
python script/tools.pyz plot_scheduling g22/measurements.csv --out g22-figure
~~~

The files are `g22-figure/fig16.csv` and `g22-figure/fig16.pdf`. With `--suite 16` the input `measurements.csv` also includes 15 historical compact diagnostics.



## Redraw the archived Figures 15 and 16

Run the following command to render the historical measurement tables and G22 workbook bundled under `app/inputs/original-scheduling/` from commit `a20f291`. It writes the original Fig. 15(a), Fig. 15(b), Fig. 16, and the corrected-broadcast companion to a new output directory.

~~~bash
python script/tools.pyz original/plot --out original-figures
~~~

The standalone redraw uses the recorded measurements and works offline from the extracted ZIP. The scheduling commands above measure the current run with Verilator.

## Results and acceptance criteria

Choose `bash script/plot.sh --source archived` to draw all seven figures from the bundled CSVs in `out/csv/`. Choose `bash script/plot.sh --source fresh` to draw the completed figures from `run/csv/` after collection. The PDFs are written to `run/figures/archived/` or `run/figures/fresh/`. See the [plotting guide](PLOTTING.md) for figure selection and directory overrides.

| Manuscript | What the command checks | Inspect |
|---|---|---|
| Fig. 1 | Bins the GSet GPU data by size, then combines those values with the other recorded measurements and literature points. The input contains 197 records. | figures/fig01.pdf and app/inputs/numba-revision/fig1/data.csv |
| Fig. 10 | Reads all eleven capacity records. The separate replay executes the original prefetch model against compressed Queen13 and Water address traces. It verifies the uncompressed trace hash and compares both rounded latency results against the paper. | figures/fig10.pdf, dram/replay.csv |
| Fig. 11 | Plots the remeasured Numba CPU/GPU times alongside the archived AMARA and JAX times. The figure uses milliseconds. The CSV retains seconds. | figures/fig11.pdf and fig11.csv |
| Fig. 12 | Compiles a fresh image for each workload and measures ten Verilator sweeps on the current RTL. The plotting program joins the single-chain rates to the chain replication factors and archived software endpoints. | rtl/throughput.csv, figures/fig12.csv and fig12.pdf |
| Fig. 13 | Recomputes fixed-temperature objective ESS and counts annealing successes for five workloads. Checks the integrated autocorrelation time and success counts against the original analyses. The CSV reports both ESS per budget and ESS/s. | figures/fig13.csv and fig13.pdf |
| Fig. 14 | Recomputes same-clock throughput ratios, derives specialized CV32E40P instruction counts from retirement counters for each core, and reads AIA trace counts and AMARA compiler instruction estimates. | figures/fig14.csv and fig14.pdf |
| Fig. 15(a) | Recompile G6/G22/G49 with balance, METIS and METIS with streaming broadcast. Observe global/local reads, owner and remote writes, operand read wait and cycles. | sched/measurements.csv, figures/fig15a_selected.pdf (quick) |
| Fig. 15(b) | Compile and simulate METIS and broadcast at 32 blocks. Compute degree, density and cut edges from the input graph and compiler placement. Eight GSet cases use the wide direct-address instruction format. | sched/measurements.csv, figures/fig15b_selected.pdf (quick) |
| Fig. 16 | Compile G22 with each chosen coloring and simulate. The paper suite measures the baseline and corrected broadcast across all five block counts. | sched/measurements.csv, figures/fig16_selected.pdf (quick) |
| Table I | Extracts EU, SU and Network from the B=32 hierarchy reports and adds the published memory estimates. Expect 558.465 mW and 0.269543 mm². | out/csv/table1.csv |

Figs. 2–9 are diagrams. Table II describes prior work and AMARA. Table I's compute estimates used a TSMC 5FFP post-synthesis netlist and the memory estimates used an analytical SRAM model. From the artifact root, run `python script/extract_table1.py out/report/area_hier.rpt out/report/component-power.rpt` to reproduce the four rows. Recreating the physical implementation would require licensed technology files and EDA tools.

### Throughput and label memory

Take the last sweep completion cycle divided by ten, including startup, for the Fig. 12 cycles per sweep. At nominal 1 GHz a single-chain rate is 1000 times the variable count divided by cycles per sweep. The six smaller workloads project eight independent copies of a four-block engine onto 32 blocks. The other five runs use all 32 blocks for one chain. Software rates in the throughput rendering table are absolute endpoints. Plots show each endpoint directly. The paper's same-clock and multichain projections have that meaning throughout the guide.

| Current memory mode | Cases |
|---|---|
| Baseline | Alarm, Water, Andes, Queen13, uf100, uf250 |
| Broadcast | G6, G22, G49, Pegasus, Zephyr |

In the current ten-sweep run, Water takes 299.1 cycles/sweep and yields 106.988 MSps per chain. G49 takes 194.8 cycles/sweep and yields 15,400.411 MSps per chain. Across the 11 workload ratios, the arithmetic means over the retained multi-chain Numba CPU and JAX-GPU endpoints are 59.832× and 6.580×. The maximum over JAX-GPU is 19.817× on Andes.

A broadcast delivery writes a remote replica and contributes to global involvement in Fig. 15(a). Count operand read waits per operand request and keep update-acceptance waits separate. At four blocks, G6 METIS takes 4,726.8 cycles per sweep and METIS with broadcast takes 5,109.1. The overhead changes with case and block count.

### Memory model, quality and architecture comparisons

* Fig. 10 uses sweeps 2–10 for the steady-window model. At 1,024 entries and modeled 100/150 ns latency, Queen13 adds 0.0%/12.8% time and Water adds 164.7%/241.8%. The traces measure instruction and data transfers.
* Fig. 13 uses 16 chains at T=2, 2,048 burn-in and 16,384 retained sweeps for autocorrelation. Trace-derived objective ESS, a per-budget projection, and a per-second rate are named separately in the CSV. The CSV generator recomputes the interval endpoints by resampling chains with the original 200 draws and seed 119011. Success uses 128 held-out anneals per setting, best objective including initialization, and a Wilson interval. Targets are G22 cut ≥13,345, G49 cut 6,000, Queen13 ≤15 conflicts and zero unsatisfied clauses for both SAT cases. At 10,000 sweeps G22 succeeds 122/128 times for each backend. AMARA has 483.04 effective samples in that sweep budget. The equal-time budget is the measured time for 10,000 single-chain GPU sweeps; AMARA uses complete sweeps at its archived rate. Quality rates use their own matched mappings. The labeled AMARA traces emulate the integer sampler in CUDA. Finite-state semantics and update order can differ between the backends.
* Fig. 14 updates the AMARA cycles using the current images and keeps the archived CV32E40P and AIA cycle counts. The initial labels match the CV32E40P inputs for all 11 workloads. The fresh AMARA partitions and colors differ from the fixed CV32E40P firmware mappings. Both rates are expressed at a nominal 1 GHz in the comparison. CV32E40P assumes ideal instruction/data prefetch and reports sweeps 2–10.
* Fig. 15(b) contrasts the optimized results for G32–34 (regular), G27–31 (random, mixed signs) and G39–42 (hub-heavy, mixed signs). A random graph's median throughput is 84.8% below the regular group; the hub-heavy median is 27.1% below the random group, with 6.95× its median maximum degree. Separate topology ratios use Pegasus levels 6→12 and Zephyr levels 4→10.
* Fig. 16 reports ten-sweep means including startup. At 16 blocks, decoupled and aware-iterative coloring take 2,476.0 and 2,442.6 cycles/sweep on the baseline, and 1,672.0 and 1,584.2 with broadcast.

## Additional execution paths

Run the frontend, METIS backend and Verilator on a newly compiled mapping. This also checks that an extracted archive works independently of Git metadata. This public compiler experiment uses the baseline label-memory format. The Fig. 12 workflow builds fresh workload-specific images with the native compiler.

~~~bash
python script/tools.pyz generate/rtl_scaling --case G6 --blocks 4 --sweeps 3 --out compiled-g6
~~~

The original CPU, RTX 5090, and compiler wall times are archived measurements. Use `script/tools.pyz generate/chain_scaling` to measure the current Numba sampler on another host. The earlier run of this optional experiment used Numba 0.64.0. Hardware, thread count and compilation state affect timing.

For optional Fig. 13 recollection on an RTX 5090, use NVIDIA's driver and CUDA 12.8 (nvcc 12.8.93, sm_120). With nvcc on PATH the command below builds the collector and checks every sampled value and endpoint against the selected archive. Use --case to recollect a workload or --case all for the 45 stored experiment configurations. This optional path requires GPU hardware. The CPU figure analysis reads saved trajectories. For new trajectories without GPU hardware, the same collector accepts --device cpu and compares every sample and endpoint.

~~~bash
python script/tools.pyz cuda_quality --experiment G22_AMARA_fixed --out cuda-g22
~~~

See the [data provenance](PROVENANCE.md) for input definitions and third-party attribution. The ZIP records its base revision in docs/REVISION. A +worktree suffix identifies local edits. SHA256SUMS identifies the exact contents of the distributed files.
