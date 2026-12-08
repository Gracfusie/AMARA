# Plot Figures 10–16

Run from the artifact root. Each script reads its `fig-NN-component.csv` tables from `out/csv/` and writes one PDF. The default output is `figN.pdf` in the current directory.

```sh
python script/plot_fig_10.py --output results/fig10.pdf
python script/plot_fig_12.py --output results/fig12.pdf
```

The bundled CSVs are the golden results from AutoDL, including the native-compiler timings for the AMARA series in Fig. 11. Run `python script/tools.pyz run_experiments --out review` to regenerate the current AMARA measurement tables and draw the corresponding PDFs. To draw from a saved copy of the tables, pass its directory with `--data-dir`. See the [measurement commands](GENERATING.md#run-figures-1016-from-the-artifact-root).

The Figure 12 and Figure 15 scripts export unmarked panels.

| Figures | Verified plotting environment |
|---|---|
| 11, 16 | Python 3.12, matplotlib 3.10.0, numpy 2.2.6, fonttools 4.55.3, openpyxl 3.1.5 |
| 10, 12, 13, 14, 15 | matplotlib 3.11.2, numpy 2.5.3, fonttools 4.66.1, pillow 12.3.0, pypdf 6.20.0, openpyxl 3.1.5 |

Install the two sets of packages in separate Python environments to match the archived plotting environments.

The scripts register fonts from `app/inputs/rebuttal-plots/fonts/` for the current process. Figures 11 and 16 use the July revision in fonts/july. The October plots use the regular, bold and italic files in fonts. Reviewers can omit the Asap TTFs and retain fonts/fallback for PT Sans Narrow. This changes text metrics and the resulting PDF. Font licenses are included alongside the fonts.

| Entry | Original plotting source in AMARA-replication |
|---|---|
| 10 | rebuttal/figures_20261010/external_compact.py |
| 11 | data-support/pfigure/throughput/compile11.py |
| 12 | rebuttal/figures_20261010/throughput.py, plot_paper |
| 13 | rebuttal/figures_20261010/sampling_quality_expanded.py |
| 14 | rebuttal/figures_20261011_risc_comparison/build.py |
| 15 | data-support/pfigure/throughput/sche-valid-combined-oneread-rw-readwait-height75.py, sensitivity.py, sensitivity_metis.py and combine_05_2.py in rebuttal/figures_20261010 |
| 16 | data-support/pfigure/throughput/balance-g22.py |

The July entries retain the submitted 7-point typography and original creation dates. Figure 13 preserves the inline CID font dictionary used in the submitted PDF.
