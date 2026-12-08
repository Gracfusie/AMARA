"""Draw the 1024-entry working sets and spill panels from external_compact.py."""
import numpy as np
from matplotlib.ticker import FixedLocator, FixedFormatter
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from figure_csv import read_tables
from rebuttal.style import COLORS, EDGE_PT, WORKLOADS, export, figure, plot_args, workload_axis


def main():
    args = plot_args(10)
    replays, spill = read_tables(10, args.data_dir, "replays", "spill150")
    rows = []
    for r in replays:
        if (r["i_entries"], r["d_entries_per_lane"], r["latency_ns"]) != ("1024", "1024", "100"):
            continue
        workload = {"queen": "Queen13", **{w.lower(): w for w in WORKLOADS}}[r["case"]]
        rows.append(dict(workload=workload, instruction_entries_max_per_eu=r["max_i_entries_per_eu"],
                         data_entries_max_per_lane=r["max_d_entries_per_lane"],
                         nominal_i_overflow=str(int(r["max_i_entries_per_eu"]) > 1024),
                         nominal_d_overflow=str(int(r["max_d_entries_per_lane"]) > 1024),
                         nominal_dram_gbps_at_sram_throughput=r["steady_dram_gbps_at_sram_throughput"],
                         nominal_latency100_slowdown_pct=r["model_slowdown_pct"]))
    rows.sort(key=lambda r: WORKLOADS.index(r["workload"]))
    spill_names = {"queen": "Queen13", **{w.lower(): w for w in WORKLOADS}}
    extension = {spill_names[r["case"]]:
                 {"model_slowdown_pct": r["added_time_percent"]} for r in spill}
    assert [r["workload"] for r in rows] == WORKLOADS
    selected = [r for r in rows if "True" in (r["nominal_i_overflow"], r["nominal_d_overflow"])]
    positions = np.arange(len(selected))

    width, height = 90, 36
    fig = figure(height)
    # The original plot rectangle was 74.25 mm wide; panel (a) uses exactly 3/5.
    ax = fig.add_axes([8.5/width, 9.5/height, 44.55/width, 22.5/height])
    x = np.arange(len(rows))
    for offset, key, color, label in (
        (-.18, "instruction_entries_max_per_eu", COLORS["instr"], "EU Instr Memory"),
        (.18, "data_entries_max_per_lane", COLORS["data"], "lane Data Memory"),
    ):
        values = np.array([float(r[key])/1024 for r in rows])
        ax.bar(x+offset, values, .34, color=color, label=label,
               edgecolor="black", linewidth=EDGE_PT, zorder=3)
        zero = values == 0
        ax.plot(x[zero]+offset, np.zeros(zero.sum()), "o", color=color,
                markeredgecolor="black", markeredgewidth=.4, markersize=1.5,
                clip_on=False, zorder=4)
    ax.axhline(1, color="black", linestyle="--", linewidth=.5)
    ax.set_yscale("symlog", base=2, linthresh=1, linscale=1)
    ax.set_ylim(0, 10)
    ax.yaxis.set_major_locator(FixedLocator([0, 1, 2, 4, 8]))
    ax.yaxis.set_major_formatter(FixedFormatter(["0", "1", "2", "4", "8"]))
    ax.set_ylabel("Depth (x1024 Entry)", labelpad=2)
    ax.set_title("(a) Instr/Data Memory working sets", loc="left", pad=2)
    workload_axis(ax)
    ax.set_xticks(x, WORKLOADS, rotation=75, ha="right")
    ax.tick_params(axis="x", pad=1)
    ax.tick_params(axis="y", pad=1)
    ax.legend(loc="upper left", ncol=2, frameon=False, columnspacing=.5,
              handlelength=.9, handletextpad=.3, borderaxespad=.2)

    for y, title, ylabel in (
        (22.5, "(b) Spill demand", "GB/s"),
        (7, "(c) Added time", "%"),
    ):
        right = fig.add_axes([64/width, y/height, 25/width, 9.5/height])
        if ylabel == "GB/s":
            series = [(0, .52, [float(r["nominal_dram_gbps_at_sram_throughput"]) for r in selected], COLORS["instr"], None)]
        else:
            series = [(-.17, .30, [float(r["nominal_latency100_slowdown_pct"]) for r in selected], COLORS["amara"], "100 ns"),
                      (.17, .30, [float(extension[r["workload"]]["model_slowdown_pct"]) for r in selected], COLORS["cv"], "150 ns")]
        for offset, barwidth, values, color, label in series:
            bars = right.bar(positions+offset, values, barwidth, color=color, edgecolor="black",
                             linewidth=EDGE_PT, zorder=3, label=label)
            for bar, value in zip(bars, values):
                right.annotate(f"{value:.1f}", (bar.get_x()+bar.get_width()/2, value),
                               xytext=(0, 1.5), textcoords="offset points", ha="center")
                if value == 0:
                    right.plot(bar.get_x()+bar.get_width()/2, 0, "o", markersize=1.5,
                               color=color, markeredgecolor="black", clip_on=False)
        right.set_xlim(-.6, max(1, len(selected)) - .4)
        if ylabel == "GB/s":
            high = max(series[0][2], default=0)
            right.set_ylim(0, max(180, np.ceil(high * 1.25 / 50) * 50))
            right.set_yticks([0, max(150, np.floor(high / 50) * 50)])
        else:
            high = max((value for item in series for value in item[2]), default=0)
            limit = max(200, np.ceil(high*1.25/50)*50)
            right.set_ylim(0, limit); right.set_yticks([0, np.floor(high/50)*50])
            right.legend(loc="upper left", frameon=False, fontsize=5.2,
                         handlelength=.9, handletextpad=.3, borderaxespad=.15, labelspacing=.2)
        right.set_xticks(positions, [r["workload"] for r in selected])
        right.tick_params(axis="both", pad=1)
        right.set_ylabel(ylabel, labelpad=1)
        right.set_title(title, loc="left", pad=2)
        right.grid(axis="y", alpha=.25); right.set_axisbelow(True)
    export(fig, args.output, "external-memory", 90, 36)


if __name__ == "__main__":
    main()
