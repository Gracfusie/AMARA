"""Draw the compilation times for AMARA and the software baselines."""

from datetime import datetime
import os
import time

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from figure_csv import read_tables
from rebuttal.style import plot_args, paper_font

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.ticker import FuncFormatter


MM_PER_INCH = 25.4
FIG_WIDTH_MM = 90.0
FIG_HEIGHT_MM = 43.0
AX_WIDTH_MM = 80.0
AX_HEIGHT_MM = 30.0
FRAME_WIDTH_PT = 0.5
BAR_EDGE_WIDTH_PT = 0.5
CLUSTER_STEP = 0.76
Y_CUTOFF_MS = 5000.0
Y_LABEL_TOP_MS = 6700.0


def main() -> None:
	args = plot_args(11)
	output_path = args.output

	mpl.rcParams.update(
		{
			"font.family": paper_font("july"),
			"pdf.fonttype": 42,
			"font.size": 7,
			"axes.titlesize": 7,
			"axes.labelsize": 7,
			"axes.linewidth": FRAME_WIDTH_PT,
			"xtick.labelsize": 7,
			"xtick.major.width": FRAME_WIDTH_PT,
			"ytick.labelsize": 7,
			"ytick.major.width": FRAME_WIDTH_PT,
			"legend.fontsize": 6,
			"figure.dpi": 180,
		}
	)

	benchmarks = []
	series_names = ["MCMCIR-AMARA", "numba-CPU", "numba-GPU", "thrml-GPU"]
	series_data = {name: [] for name in series_names}

	rows, = read_tables(11, args.data_dir, "compile-times")
	timings = {r["case"].strip(): r for r in rows}
	for name in ("Pegasus-8", "Zephyr-8", "G6", "G22", "G49", "queen13_13", "uf100", "uf250", "Alarm", "Water", "Andes"):
		row = timings[name]
		benchmarks.append(row["case"])
		for series, field in zip(series_names, ("amara_seconds", "numba_cpu_seconds", "numba_gpu_seconds", "thrml_gpu_seconds")):
			series_data[series].append(float(row[field]) * 1000)

	x = np.arange(len(benchmarks)) * CLUSTER_STEP
	width = 0.185
	colors = ["#2D6A4F", "#3A86C8", "#E07A5F", "#7A5195"]

	fig = plt.figure(figsize=(FIG_WIDTH_MM / MM_PER_INCH, FIG_HEIGHT_MM / MM_PER_INCH))
	ax_left_mm = FIG_WIDTH_MM - AX_WIDTH_MM - 2.0
	ax_bottom_mm = 6.0
	ax = fig.add_axes(
		[
			ax_left_mm / FIG_WIDTH_MM,
			ax_bottom_mm / FIG_HEIGHT_MM,
			AX_WIDTH_MM / FIG_WIDTH_MM,
			AX_HEIGHT_MM / FIG_HEIGHT_MM,
		]
	)

	for idx, name in enumerate(series_names):
		offset = (idx - (len(series_names) - 1) / 2.0) * width
		values = np.array(series_data[name], dtype=float)
		clipped_values = np.where(np.isnan(values), np.nan, np.minimum(values, Y_CUTOFF_MS))
		ax.bar(
			x + offset,
			clipped_values,
			width=width,
			label=name,
			color=colors[idx],
			edgecolor="black",
			linewidth=BAR_EDGE_WIDTH_PT,
		)

		for x_center, raw_v in zip(x + offset, values):
			if np.isnan(raw_v):
				continue
			is_clipped = raw_v > Y_CUTOFF_MS
			text_y = Y_CUTOFF_MS + 260.0 if is_clipped else raw_v + 85.0
			ax.text(
				x_center + width * 0.06,
				text_y,
				f"{raw_v:.0f}",
				ha="center",
				va="bottom",
				rotation=90,
				fontsize=6,
			)
			if is_clipped:
				# Draw a bar-break symbol at the clipping height.
				dx = width * 0.22
				dy = 110.0
				ax.plot([x_center - dx, x_center + dx], [Y_CUTOFF_MS - dy, Y_CUTOFF_MS + dy], color="black", linewidth=BAR_EDGE_WIDTH_PT)
				ax.plot([x_center - dx, x_center + dx], [Y_CUTOFF_MS - dy - 90.0, Y_CUTOFF_MS + dy - 90.0], color="black", linewidth=BAR_EDGE_WIDTH_PT)

	cluster_half_width = ((len(series_names) - 1) / 2.0) * width + width / 2.0
	ax.set_xlim(x[0] - cluster_half_width, x[-1] + cluster_half_width)
	ax.margins(x=0)
	ax.set_ylim(0.0, Y_LABEL_TOP_MS)
	ax.set_yticks(np.arange(0.0, Y_CUTOFF_MS + 1.0, 1000.0))
	ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{int(round(v / 1000.0))}"))

	ax.set_xticks(x)
	ax.set_xticklabels(benchmarks, rotation=15, ha="right")
	ax.tick_params(axis="x", bottom=False, length=0, pad=0)
	ax.set_ylabel("")
	y5_axes = Y_CUTOFF_MS / Y_LABEL_TOP_MS
	ax.text(-0.075, y5_axes + 0.015, "× 10³", transform=ax.transAxes, ha="left", va="bottom")
	# ax.set_xlabel("Benchmark")
	ax.grid(axis="y", alpha=0.25)
	fig.text(0.5, 0.985, "Compilation Time (ms) on Benchmarks", ha="center", va="top")
	legend = ax.legend(
		frameon=True,
		facecolor="white",
		edgecolor="0.5",
		ncol=4,
		loc="upper center",
		bbox_to_anchor=(0.5, 0.935),
		bbox_transform=fig.transFigure,
		columnspacing=0.8,
		handletextpad=0.4,
	)
	legend.get_frame().set_linewidth(FRAME_WIDTH_PT)
	# Matplotlib 3.10.0 serializes a naive date using the local timezone.
	if hasattr(time, "tzset"):
		os.environ["TZ"] = "JST-9"
		time.tzset()
	fig.savefig(output_path, metadata={"CreationDate": datetime.fromisoformat("2026-08-01T01:52:22")})
	plt.close(fig)

	print(f"Saved: {output_path}")


if __name__ == "__main__":
	main()
