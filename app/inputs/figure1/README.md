# Figure 1

`data.csv` contains 197 source records:

- `case`: workload name.
- `size`: total factor evaluations per sweep, including all replicated chains.
- `throughput`: million variable updates per second (MSps).
- `hardware`: computing platform.

Other columns provide grouping, chain count, measurement range, sources and notes.
The plot takes medians in six GSet GPU size bins; other points use the listed values.
BigLittleMCA points represent different ASIC capacities.

```bash
python script/tools.pyz plot_fig1 --data app/inputs/figure1/data.csv
```

Requires Matplotlib. Outputs `output/figure1.pdf` and `.png`; paper annotations
are added separately.
