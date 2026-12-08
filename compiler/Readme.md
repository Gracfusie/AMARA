## Config

### `COLORING_ALGORITHM`

- 0: naive greedy
- 1: welsh powell
- 2: dsatur
- 3: manual file reading
- 4: partition-aware coloring with selective retries after partitioning. It starts from peak-aware coloring, keeps the issue order, and only accepts a smaller palette after every vertex is legally reassigned. An unsuccessful 100,000-step attempt is retried only when at most 1% of vertices (at least one vertex) remained unassigned at its best step; four attempts are allowed per color removal.

The Python backend builds its C++17 refinement helper with `g++` on first use and reuses it from `$XDG_CACHE_HOME/amara/coloring` (default `~/.cache/amara/coloring`). Recoloring time includes this first build. Set `COLORING_SELECTIVE_RETRY = 1` to explicitly select the new policy, including in the Fig. 16 profiles. Existing explicit peak, replica, early-publish and extra-color configurations retain their original policy unless selective retries are explicitly enabled.

### `PARTITIONING_ALGORITHM`

- 0: hash partitioning
- 1: detailed balanced partitioning
- 2: detailed balanced LDG partitioning
- 4: METIS partitioning
- 6: KaHyPar partitioning
- 5: manual mapping

## Native selective compiler

The Linux x86-64 executable at `compiler/bin/amara-compile` takes a GGIR, a numeric configuration file, a hardware profile, and a **new** output directory. The binary includes the partitioner and recoloring solver and runs without Python or a network connection. From the artifact root, for example:

```sh
compiler/bin/amara-compile input.ggir config.txt stream /tmp/amara-output
```

The output directory contains `hex/`, `metadata.tmp`, and `label_init.tmp` for the RTL simulator. Broadcast profiles also produce the multicast routing images and oracle. The compiler accepts inline GGIR factors used by Fig. 12 and Fig. 15 (including Assign tensors and CNF). It implements the selective policy with balance or METIS partitioning. The existing Python entry point supports additional modes such as only-GL, external data inputs and manual mapping.

| Profile | Intended consumer |
| --- | --- |
| `ae` | Current AE encoder. The configuration's `NEW_LMEM_ENABLE` selects the label format. |
| `legacy20` | Fig. 12 legacy, 20-bit instruction format |
| `legacy` | Fig. 15 balance and METIS, 21-bit legacy format |
| `stream` | Fig. 12 broadcast images, and Fig. 15 broadcast on ordinary GSet graphs |
| `prefix` | Fig. 15 broadcast on G55, G56, G58, G59, G60, G61, G63 and G64 |
| `direct` | Fig. 15 broadcast on Pegasus and Zephyr |

For the historical profiles, specify the block count, partitioner and data-bank setting used in the experiment. The hardware profile selects the final instruction and label layout. Fig. 12 uses `DATA_SRAM_BANK_WORDS = 8192` on Water and its five broadcast workloads, and omits it on the other five workloads. Fig. 15 uses 8192 throughout. For example, G22 in Fig. 15(b) uses:

```text
COLORING_ALGORITHM = 4
COLORING_SELECTIVE_RETRY = 1
PARTITIONING_ALGORITHM = 4
PARTITION_COUNT = 32
LABEL_INIT_SEED = 233
DATA_SRAM_BANK_WORDS = 8192
```

### Build from source

Use CMake 3.14 or newer, a C compiler and a C++17 compiler. The validated binary was built on Linux with GCC/libstdc++ 8.5. The search uses the standard library's shuffle implementation, so verify the golden images when changing toolchains. CMake downloads the SHA-256-pinned PyMetis source distribution and compiles its vendored **C** library. To build offline, supply its unpacked directory as `-DFETCHCONTENT_SOURCE_DIR_PYMETIS=/path/to/pymetis-2025.2.2`.

```sh
./compiler/build_native.sh
out/native-build/amara-compile input.ggir config.txt stream /tmp/amara-output
```

Run the script from the artifact root. It uses GNU Make and defaults to four parallel build jobs. To select a build directory and pass CMake options, for example for an offline build, run:

```sh
./compiler/build_native.sh /tmp/amara-build -DFETCHCONTENT_SOURCE_DIR_PYMETIS=/path/to/pymetis-2025.2.2
```

The native build adapts the vendored METIS disconnected-input preflight to match the AE retry's effective contiguity refinement on disconnected graphs such as G55. It leaves the upstream source tree untouched. The CMake project records the change applied to its build copy of kmetis.c.

From the compiler directory the Make target `machinecode_gen_native` uses the bundled executable. `IR_GGIR_FILE`, `NATIVE_CONFIG`, `NATIVE_PROFILE`, and `NATIVE_OUT` can be supplied on the make command line. The default hardware profile is `ae`.
