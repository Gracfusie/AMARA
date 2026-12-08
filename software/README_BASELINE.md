# Baseline Gibbs Sampler for Graphical Models

Optional environment setup and sampler comparison commands are in [scripts/](scripts/).

Gibbs sampling framework on universal platforms (CPU, GPU) for probabilistic graphical models defined in GGIR (Graphical Gibbs IR) format.

## Project Structure

```
Grace-General-Gibbs/
├── gibbs_sampler/          # Core sampling library
│   ├── __init__.py         # Package exports
│   ├── model.py            # Data structures (GraphicalModel, Variable, Factor)
│   ├── parser.py           # GGIR format parser
│   └── sampler.py          # Gibbs sampling implementation
├── main.py                 # Command-line interface
├── example_usage.py        # Usage examples
└── README_GIBBS.md         # This file
```

## Usage

### Basic Example

```bash
python main.py ../compiler/frontend_gen/maxcut_G59.ggir ./configs/example_basic_sampling_seq.json 
```

### Backend Configuration (Numba)

Sampling backend is configured via JSON `backend`. It supports `cpu/gpu` and `sequential/chromatic` subfields, similar to schedule-style config.

```json
"backend": {
  "cpu": {
    "selected": "chromatic",
    "sequential": { "enabled": true },
    "chromatic": { "enabled": true }
  },
  "gpu": {
    "selected": "chromatic",
    "sequential": { "enabled": false },
    "chromatic": { "enabled": false }
  }
}
```

Current behavior:

- `cpu.sequential`: numba sequential sweep backend
- `cpu.chromatic`: numba chromatic backend (group-by-color, group-internal parallel compute)
- `gpu.chromatic` / `gpu.sequential`: accepted in config and currently falls back to CPU numba path with runtime notice

Determinism rule for chromatic mode: random numbers are pre-generated once per sweep (`u[var]`) and consumed by fixed variable index mapping, so repeated runs with the same seed are reproducible.

### How To Run With Backend Config

`main.py` usage:

```bash
python main.py <model.ggir> <config.json>
```

Example:

```bash
python main.py ../compiler/frontend_gen/tsp_8_qubo.ggir ./configs/example_basic_sampling_seq.json
```

At runtime, CLI prints backend information, for example:

- `Requested backend: cpu.chromatic`
- `Active backend: cpu.chromatic (numba=True)`
- `Chromatic groups: <N>`

`backend` supports multiple shapes:

```json
"backend": "cpu_chromatic"
```

```json
"backend": { "type": "cpu_chromatic" }
```

```json
"backend": {
  "device": "cpu",
  "mode": "sequential"
}
```

```json
"backend": {
  "cpu": { "selected": "sequential" },
  "gpu": { "selected": "chromatic" }
}
```

### Runtime Comparison Between Backends

For fair comparison, keep these fields identical between configs:

- same model file
- same `iterations` / `burnin` / `thin`
- same `temperature` schedule
- same `seed`
- only change `backend`

Run `main.py` directly with two configs that differ only in `backend`.

Example (sequential):

```bash
python main.py ../compiler/frontend_gen/tsp_8_qubo.ggir ./configs/config_seq.json
```

Example (chromatic):

```bash
python main.py ../compiler/frontend_gen/tsp_8_qubo.ggir ./configs/config_chr.json
```

`main.py` now prints the two metrics needed for comparison:

- `Absolute time: <t> s`
- `Throughput: <x> sweeps/s, <y> samples/s`

Compare those lines between the two runs.

### Factor Count Output

The CLI prints two factor counts when loading a model:

- `Total factors (local refs)`: sum of `len(var.factors)` over all variables.
  - This is an adjacency-style count used for conditional updates.
  - Pairwise factors appear once per endpoint, so an edge `(i, j)` contributes two local references.
- `Total factors (unique global)`: number of de-duplicated factors in `model.get_global_factors()`.
  - This count is used for total energy accumulation.
  - Each undirected pairwise factor is counted once.

Global factors can be rebuilt from local factors, given that the scope (a.k.a input argument) of an factor is unique (factors with same scope should be merged).

For a fully connected model with `n` variables and one unary factor per variable:

- local refs: `n * n`
- unique global: `n(n-1)/2 + n`

### Python API

```python
from gibbs_sampler import load_model, GibbsSampler

# Load model from GGIR file
model = load_model('input.ggir')

# Create sampler
sampler = GibbsSampler(model, temperature=1.0)
sampler.initialize_random(seed=42)

# Run sampling
samples = sampler.run(
    num_iterations=1000,
    burn_in=100,
    thin=1
)

# Access results
current_state = sampler.get_current_state()
total_energy = sampler.compute_total_energy()
```

## GGIR Format

The GGIR format describes a probabilistic graphical model:

```
VP(0) 2 *              # Variable 0: 2 labels, multiply factors
1 Data(D0) $           # Unary factor
2 Potts(1) 5 $         # Pairwise factor with variable 5

VP(1) 2 *
2 Potts(1) 0 $
2 Potts(1) 3 $

...

D0 2                   # Data dimension definitions
D1 2
```

### Format Specification

- `VP(index) num_labels */+`: Define a variable
  - `index`: Variable index (0-based)
  - `num_labels`: Number of possible labels
  - `*` or `+`: Combine factors by multiplication or addition

- `arity FactorType(params) neighbors $`: Define a factor
  - `arity`: Number of variables (1=unary, 2=pairwise)
  - `FactorType(params)`: Factor function and parameters
  - `neighbors`: Indices of neighbor variables
  - `$`: Line terminator

- `Dxx size`: Data dimension specification

## Extending with Custom Factors

```python
from gibbs_sampler import FactorFunction, GibbsSampler

class MyCustomFactor(FactorFunction):
    def __init__(self, param):
        self.param = param
    
    def evaluate(self, labels, **kwargs):
        # Implement your factor function
        return custom_computation(labels, self.param)

# Register with sampler
sampler = GibbsSampler(model)
sampler.register_factor('MyFactor', lambda p: MyCustomFactor(p))
```

## Algorithm Details

The Gibbs sampler follows this procedure:

1. **Initialize**: Set all variables to random or uniform labels
2. **Iterate** for each sampling step:
   - For each variable in order:
     - Compute conditional energy for each possible label
     - Convert to probabilities via Boltzmann distribution
     - Sample new label from categorical distribution
3. **Collect samples** after burn-in, with optional thinning

### Energy Computation

For a variable $x_i$ with label $\ell$:

$$E(x_i = \ell \mid \mathbf{x}_{-i}) = \sum_{\text{factors}} \phi(x_i = \ell, \mathbf{x}_{\text{neighbors}})$$

Probability via Boltzmann:

$$P(x_i = \ell \mid \mathbf{x}_{-i}) \propto \exp\left(-\frac{E(x_i = \ell)}{T}\right)$$

where $T$ is the temperature parameter.

## Examples

Run the example script to see various usage patterns:

```bash
python example_usage.py
```
