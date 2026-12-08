# compared_sampler

`compared_sampler` is an independent sampler package under `software/` that reuses:
- model/parser from `gibbs_sampler` (`load_model`)
- temperature schedules from `gibbs_sampler.temperature_schedule`

It implements Glauber dynamics with acceptance probability:

\[
P(\text{accept}) = \sigma(-\beta \Delta E),\quad \beta=1/T
\]

where `σ(x) = 1 / (1 + exp(-x))`.

## Proposal modes

1. `bit_flip`
   - Pick one random bit from the binary encoding of current label.
   - Flip that bit (`0 <-> 1`).
   - If flipped label is outside `[0, num_labels-1]`, reject immediately.

2. `adjacent`
   - Pick direction `+1` or `-1` with equal probability.
   - Propose `label +/- 1`.
   - If result is outside `[0, num_labels-1]`, reject immediately.

## Sweep definition

One `step()` is exactly one full sweep over all variables (visit each variable once).

## Usage

```python
from compared_sampler import load_model, GlauberSampler, create_schedule

model = load_model("../compiler/frontend_gen/mesh_n32_l2.ggir")
schedule = create_schedule("linear", initial_temp=2.0, final_temp=0.5, total_iterations=1000)

sampler = GlauberSampler(
    model=model,
    temperature=1.0,
    temperature_schedule=schedule,
    proposal="bit_flip",  # or "adjacent"
)

sampler.initialize_random(seed=233)
samples = sampler.run(num_iterations=1000, burn_in=100, thin=1)
```

For convenience, you can also use:
- `BitFlipGlauberSampler(...)`
- `AdjacentLabelGlauberSampler(...)`
