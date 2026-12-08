"""Draw the baseline and broadcast scheduling measurements for G22."""

from datetime import datetime
import os
import time

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from figure_csv import read_tables
from rebuttal.style import paper_font, plot_args

import matplotlib.pyplot as plt
import numpy as np


MM_PER_INCH = 25.4
FIG_WIDTH_MM = 90.0
FIG_HEIGHT_MM = 42.0
SUBPLOT_WIDTH_MM = 37.0
AX_HEIGHT_MM = 24.0
AX_BOTTOM_MM = 7.0
X_STEP = 0.72
FONT_SIZE_PT = 7
FRAME_WIDTH_PT = 0.5
BAR_EDGE_WIDTH_PT = 0.5
STROKE_WIDTH_PT = 0.75
MARKER_SIZE_PT = 2.8
BAR_COLORS = ["#CFE5F5", "#7FB3D5", "#2E75B6"]
TITLE_PAD_PT = 10.25
PANEL_TITLE_SIZE_PT = 7
PARTITIONS = (4, 8, 16, 32, 64)


def measured_series(data_dir):
	rows, = read_tables(16, data_dir, "broadcast")
	measurements = {(r["method"], int(r["blocks"])): float(r["cycles"]) for r in rows
	                if r["figure"] == "16" and r["case"] == "G22"}
	keys = [(f"{mode}-{policy}", blocks) for mode in ("baseline", "broadcast")
	        for policy in ("decouple", "aware", "aware_iterative") for blocks in PARTITIONS]
	if len(rows) != len(keys) or set(measurements) != set(keys):
		raise ValueError("Fig. 16 requires the 30 baseline and broadcast G22 measurements")
	cycles = np.array([measurements[key] for key in keys]).reshape(6, len(PARTITIONS))
	if not np.all(np.isfinite(cycles) & (cycles > 0)):
		raise ValueError("Fig. 16 cycle counts must be finite and positive")
	return cycles


def draw_panel(
	ax,
	title: str,
	decouple: np.ndarray,
	adjust: np.ndarray,
	recolor: np.ndarray,
	x: np.ndarray,
	xlabels: list[str],
	show_ratio_ticks: bool,
	cycle_ylim: tuple[float, float],
	show_cycle_ticks: bool,
	ratio_ylim: tuple[float, float],
) -> tuple[list, list]:
	bar_w = 0.22
	ax.bar(x - bar_w, decouple, width=bar_w, label="decouple", color=BAR_COLORS[0], edgecolor="black", linewidth=BAR_EDGE_WIDTH_PT)
	ax.bar(x, adjust, width=bar_w, label="aware", color=BAR_COLORS[1], edgecolor="black", linewidth=BAR_EDGE_WIDTH_PT)
	ax.bar(x + bar_w, recolor, width=bar_w, label="aware-iterative", color=BAR_COLORS[2], edgecolor="black", linewidth=BAR_EDGE_WIDTH_PT)

	ax.set_ylim(*cycle_ylim)
	ax.set_xticks(x)
	ax.set_xticklabels(xlabels)
	ax.grid(axis="y", alpha=0.25)
	ax.tick_params(axis="y", labelleft=show_cycle_ticks, left=show_cycle_ticks)
	ax.tick_params(axis="x", pad=-1)
	half_span = bar_w * 1.5
	ax.set_xlim(x[0] - half_span, x[-1] + half_span)
	ax.margins(x=0)

	line_ax = ax.twinx()
	adjust_ratio = np.where(decouple > 0, adjust / decouple * 100.0, 0.0)
	recolor_ratio = np.where(decouple > 0, recolor / decouple * 100.0, 0.0)
	line_ax.plot(
		x,
		adjust_ratio,
		marker="o",
		markersize=MARKER_SIZE_PT,
		linestyle="-",
		color=BAR_COLORS[1],
		linewidth=STROKE_WIDTH_PT,
		label="aware/decouple",
	)
	line_ax.plot(
		x,
		recolor_ratio,
		marker="s",
		markersize=MARKER_SIZE_PT,
		linestyle="--",
		color=BAR_COLORS[2],
		linewidth=STROKE_WIDTH_PT,
		label="aware-iterative/decouple",
	)
	line_ax.set_ylim(*ratio_ylim)
	line_ax.set_xlim(x[0] - half_span, x[-1] + half_span)
	line_ax.tick_params(axis="y", labelright=show_ratio_ticks, right=show_ratio_ticks)

	h1, l1 = ax.get_legend_handles_labels()
	h2, l2 = line_ax.get_legend_handles_labels()
	return h1 + h2, l1 + l2


def main() -> None:
	args = plot_args(16)

	plt.rcParams.update(
		{
			"font.family": paper_font("july"),
			"pdf.fonttype": 42,
			"font.size": FONT_SIZE_PT,
			"axes.titlesize": FONT_SIZE_PT,
			"axes.labelsize": FONT_SIZE_PT,
			"axes.linewidth": FRAME_WIDTH_PT,
			"xtick.labelsize": FONT_SIZE_PT,
			"xtick.major.width": FRAME_WIDTH_PT,
			"ytick.labelsize": FONT_SIZE_PT,
			"ytick.major.width": FRAME_WIDTH_PT,
			"legend.fontsize": FONT_SIZE_PT,
		}
	)

	partitions = [str(blocks) for blocks in PARTITIONS]
	x = np.arange(len(partitions)) * X_STEP
	right_title = "metis+broadcast"
	all_cycles = measured_series(args.data_dir)
	left, right = all_cycles[:3], all_cycles[3:]
	ratios = np.concatenate((left[1:] / left[0], right[1:] / right[0])) * 100
	ratio_ylim = (min(70, float(ratios.min()) - 2), max(103, float(ratios.max()) + 2))
	cycle_min = float(np.min(all_cycles))
	cycle_max = float(np.max(all_cycles))
	cycle_pad = max((cycle_max - cycle_min) * 0.12, 20.0)
	cycle_ylim = (cycle_min - cycle_pad, cycle_max + cycle_pad)

	fig = plt.figure(figsize=(FIG_WIDTH_MM / MM_PER_INCH, FIG_HEIGHT_MM / MM_PER_INCH))
	subplot_w = SUBPLOT_WIDTH_MM / FIG_WIDTH_MM
	outer_margin = (1.0 - 2.0 * subplot_w) / 2.0
	ax_h = AX_HEIGHT_MM / FIG_HEIGHT_MM
	ax_y = AX_BOTTOM_MM / FIG_HEIGHT_MM
	ax_left = fig.add_axes([outer_margin, ax_y, subplot_w, ax_h])
	ax_right = fig.add_axes([outer_margin + subplot_w, ax_y, subplot_w, ax_h])

	handles, labels = draw_panel(ax_left, "metis", *left, x, partitions, False, cycle_ylim, True, ratio_ylim)
	draw_panel(ax_right, right_title, *right, x, partitions, True, cycle_ylim, False, ratio_ylim)
	bar_handles, bar_labels = handles[:3], labels[:3]
	ratio_handles, ratio_labels = handles[3:], labels[3:]

	left_pos = ax_left.get_position()
	right_pos = ax_right.get_position()
	top_label_y = max(left_pos.y1, right_pos.y1) + 0.014
	fig.text(left_pos.x0 - 0.012, top_label_y, "(sweep cycles)", ha="left", va="bottom", fontsize=FONT_SIZE_PT)
	fig.text(right_pos.x1 + 0.01, top_label_y, "Ratio (%)", ha="right", va="bottom", fontsize=FONT_SIZE_PT)
	bottom_title_y = 0.05
	fig.text((left_pos.x0 + left_pos.x1) / 2.0, bottom_title_y, "metis", ha="center", va="bottom", fontsize=PANEL_TITLE_SIZE_PT)
	fig.text((right_pos.x0 + right_pos.x1) / 2.0, bottom_title_y, right_title, ha="center", va="bottom", fontsize=PANEL_TITLE_SIZE_PT)

	fig.legend(
		bar_handles,
		bar_labels,
		loc="upper center",
		bbox_to_anchor=(0.5, 1.01),
		ncol=3,
		frameon=True,
		facecolor="white",
		edgecolor="0.5",
		columnspacing=0.8,
		handletextpad=0.4,
	)
	fig.legend(
		ratio_handles,
		ratio_labels,
		loc="upper center",
		bbox_to_anchor=(0.5, 0.92),
		ncol=2,
		frameon=True,
		facecolor="white",
		edgecolor="0.5",
		columnspacing=0.8,
		handletextpad=0.4,
	)
	fig.text(0.5, 0.03, "Target Partitioning Number", ha="center", va="center", fontsize=FONT_SIZE_PT)

	# Matplotlib 3.10.0 serializes a naive date using the local timezone.
	if hasattr(time, "tzset"):
		os.environ["TZ"] = "JST-9"
		time.tzset()
	fig.savefig(args.output, metadata={"CreationDate": datetime.fromisoformat("2026-08-01T01:52:21")})
	plt.close(fig)
	print(f"Saved: {args.output}")


if __name__ == "__main__":
	main()
