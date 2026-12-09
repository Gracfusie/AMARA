# CPU and GPU baseline measurements

These records preserve the software baselines measured on AutoDL on December 7, 2026. The main run used a Xeon Platinum 8470Q and a GeForce RTX 5090 at default GPU clocks. Numba ran with 25 CPU threads. The environment files list the software versions used for each batch.

| Directory | Measurements |
| --- | --- |
| `autodl-1207/` | The primary Numba CPU, Numba CUDA, THRML/JAX GPU, and MCMC-IR GPU timing and throughput data. Includes supplemental Water, Zephyr, and G1 measurements and the twenty GPU sampling trajectories for Figure 13. |
| `autodl-variability/` | Independent software timing runs, including three repeats of the main timing checks, three repeats of Water multichain throughput, and two additional checks for G22 CPU and uf100 GPU. |
| `fig11-jax/` | Supplementary JAX compilation timing repeats for Figure 11, with the per-model summary and the individual timing records. |

The timing CSVs retain the original workload, backend, endpoint, chain count, and GGIR SHA-256 when the collector recorded them. Compile times are in seconds and throughput is in millions of samples per second. Per-endpoint JSON files are included where available. The primary Numba multichain retiming covers Water, plus G1 for Figure 1. The fresh JAX replicated runs use 1,024 chains. The archived JAX workbook gives the throughput without recording its chain count.

The archived-baseline extractor reads the primary Numba measurement CSVs in `autodl-1207/` together with the bundled historical inputs for the other software endpoints. Run `python script/tools.pyz generate/endpoints --paper-sources --baseline-only --out run/baselines` from the artifact root to extract Fig. 11 compilation times and Fig. 12 throughput. See the [measurement guide](../../docs/GENERATING.md#extract-archived-cpu-and-gpu-baselines) for the source files and output tables. The plot scripts draw from [the golden CSVs](../csv/) by default.
