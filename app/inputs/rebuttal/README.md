# G6 four-block rebuttal simulations

These two archives contain the original compiled inputs, label map, expected
800-variable assignment and selected VCS log lines. The baseline comes from
`AMARA-eval-sche-rw-20261011/results/g6_balance_legacy_p4`; the broadcast
case comes from `AMARA-fig12-broadcast2-20261011/results/g6_p4_metis_push_stream_s4`.
Use a new output directory for each simulation. From the repository root:

```bash
case=g6_p4_metis_push_stream_s4
memory=broadcast
# For the legacy mapping use case=g6_balance_legacy_p4 and memory=baseline-wide.
unzip -q "app/inputs/rebuttal/$case.zip" -d "$case"
python3 compiler/frontend/gset_to_ir.py app/Gset/G6 "$case/maxcut_G6.ggir"
python3 sim/run_verilator.py --uniform-file sim/uniform.hex --memory "$memory" --hex "$case/hex" \
  --metadata "$case/metadata.tmp" --out "$case/run" +MAX_SWEEPS=10 \
  +ANNEALING_SCHEDULE=linear +INIT_T=2.0 +FINAL_T=0.1 +ANNEALING_ITER=200 \
  +MAX_CONFIG=1 > "$case/verilator.log" 2>&1
python3 software/rtl_result_analyzer.py "$case/maxcut_G6.ggir" "$case/run" "$case/label_init.tmp"
python3 sim/check_rebuttal.py "app/inputs/rebuttal/fixed-reference/$case" "$case/run" "$case/verilator.log"
```

The fixed references were generated with the rebuttal VCS Q-2020.03-SP2-7
testbenches, the same compiled workload images and the shared
`AE_FIXED_UNIFORM` driver. Both VCS reference runs completed ten sweeps with
zero pending tracker entries or errors. Both simulators produced identical
cycle counts for every sweep, request counts, mean waits and all 800 final
labels in each case. All initialized SRAM words matched (800 local and 800
global for baseline-wide, 3200 packed local words for broadcast).

The stimulus file contains a permutation of all 256 byte values. At each falling
edge, each block/lane indexes it by clock number with a fixed offset, wrapping
after 256 clocks. This is a simulator equivalence test. For stochastic
experiments omit `--uniform-file`. The original VCS results with native
stimulus remain inside each workload ZIP under `reference/`.

With Make, pass `UNIFORM_FILE=/absolute/path/to/sim/uniform.hex` to `make verilator`.
