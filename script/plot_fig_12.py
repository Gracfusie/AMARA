"""Draw the rebuttal throughput panels."""
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from figure_csv import read_tables
from rebuttal.style import EDGE_PT, WORKLOADS, export, figure, output_parser, workload_axis

COLORS = ["#7294D4", "#81C784", "#B39DDB", "#E6C65B", "#59B9BE", "#FFAB91"]

def add_bar(ax, x, height, color, width, bottom=0, hatch=None):
    return ax.bar(x, height, width=width, bottom=bottom, color=color,
                  edgecolor="black", linewidth=EDGE_PT, hatch=hatch, zorder=3)


def plot_paper(matrix, mode, width_mm=90):
    plot_height_mm = 29 * 2 / 3
    height_mm = 6 + plot_height_mm + 8
    fig = figure(height_mm=height_mm, width_mm=width_mm)
    ax = fig.add_axes([11 / width_mm, 6 / height_mm, (width_mm - 13) / width_mm, plot_height_mm / height_mm])
    w = 0.15
    for i, v in enumerate(matrix):
        # The historical variant preserves old sums; defaults show raw rates.
        x = i - 2*w
        add_bar(ax, x, v["cpu_seq"], COLORS[0], w)
        if mode == "historical":
            add_bar(ax, x, v["cpu_chr"], "#96AADB", w, bottom=v["cpu_seq"])
            add_bar(ax, x, v["cpu_replic"], "none", w,
                    bottom=v["cpu_seq"] + v["cpu_chr"], hatch="////")
        else:
            if v["cpu_chr"] > v["cpu_seq"]:
                add_bar(ax, x, v["cpu_chr"]-v["cpu_seq"], "#96AADB", w, bottom=v["cpu_seq"])
            else:
                ax.plot(x, v["cpu_chr"], marker="D", markerfacecolor="#96AADB",
                        markeredgecolor="black", markersize=2.3, markeredgewidth=EDGE_PT, zorder=5)
            cpu_bottom = max(v["cpu_seq"], v["cpu_chr"])
            if v["cpu_replic"] > cpu_bottom:
                add_bar(ax, x, v["cpu_replic"]-cpu_bottom, "none", w, bottom=cpu_bottom, hatch="////")
            else:
                ax.plot(x, v["cpu_replic"], marker="_", color="black", markersize=3, zorder=6)
        for offset, base, replicated, color in [(-1, "numba_gpu", "gpu_replic", COLORS[1]),
                                                (0, "jax", "jax_replic", COLORS[2])]:
            add_bar(ax, i+offset*w, v[base], color, w)
            if mode == "historical" and base == "numba_gpu":
                add_bar(ax, i+offset*w, v[replicated], "none", w, bottom=v[base], hatch="////")
            elif mode == "historical" and base == "jax":
                add_bar(ax, i+offset*w, v[replicated], "none", w, hatch="////")
            elif v[replicated] >= v[base]:
                add_bar(ax, i+offset*w, v[replicated]-v[base], "none", w, bottom=v[base], hatch="////")
            else:
                ax.plot(i+offset*w, v[replicated], marker="_", color="black", markersize=3, zorder=6)
        add_bar(ax, i+w, v["mlir"], COLORS[4], w)
        if v["mlir_replic"] >= v["mlir"]:
            add_bar(ax, i+w, v["mlir_replic"]-v["mlir"], "none", w,
                    bottom=v["mlir"], hatch="////")
        else:
            ax.plot(i+w, v["mlir_replic"], marker="_", color="black", markersize=3, zorder=6)
        amara = v["amara_" + mode]
        invalid = mode == "historical" and v["workload"] in ("G6", "G22")
        add_bar(ax, i+2*w, amara, COLORS[5], w, hatch="xx" if invalid else None)
        if v["replication"] > 1:
            # Resource replication extrapolation is separate from measured cycles.
            add_bar(ax, i+2*w, amara*(v["replication"]-1), "none", w,
                    bottom=amara, hatch="////" if mode == "historical" else "....")
        if invalid:
            ax.text(i+2*w, amara*1.35, "!", color="#9F1515", ha="center", fontsize=6)
    ax.set_yscale("log")
    ax.set_ylim(8e-3, 7e4)
    ax.set_yticks([1e-2, 1, 1e2, 1e4])
    ax.set_ylabel("Throughput (MSps)", labelpad=1)
    workload_axis(ax)
    ax.set_xticks(range(len(WORKLOADS)), WORKLOADS, rotation=30, ha="center")
    ax.tick_params(axis="x", pad=1, length=2, labelsize=5)
    ax.tick_params(axis="y", pad=1, length=2)
    amara_label = {"historical": "AMARA (historical)", "pull": "AMARA",
                   "multicast": "AMARA (multicast)", "best": "AMARA"}[mode]
    chr_handle = Patch(facecolor="#96AADB", edgecolor="black", linewidth=EDGE_PT, label="Numba CPU chr")
    if mode != "historical":
        chr_handle = Line2D([], [], linestyle="none", marker="D", markerfacecolor="#96AADB",
                            markeredgecolor="black", markersize=2.3, markeredgewidth=EDGE_PT,
                            label="Numba CPU chr")
    handles = [Patch(facecolor=COLORS[0], edgecolor="black", linewidth=EDGE_PT, label="Numba CPU seq"),
               chr_handle,
               Patch(facecolor=COLORS[1], edgecolor="black", linewidth=EDGE_PT, label="Numba GPU"),
               Patch(facecolor=COLORS[2], edgecolor="black", linewidth=EDGE_PT, label="JAX GPU"),
               Patch(facecolor=COLORS[4], edgecolor="black", linewidth=EDGE_PT, label="MCMC-IR GPU"),
               Patch(facecolor=COLORS[5], edgecolor="black", linewidth=EDGE_PT, label=amara_label),
               Patch(facecolor="none", edgecolor="black", linewidth=EDGE_PT, hatch="////", label="GPU chain-replica")]
    if mode != "historical":
        handles.append(Patch(facecolor="none", edgecolor="black", linewidth=EDGE_PT, hatch="....", label="AMARA chain-replica"))
    else:
        handles.append(Patch(facecolor=COLORS[5], edgecolor="black", linewidth=EDGE_PT, hatch="xx", label="Invalid old refresh"))
    fig.legend(handles=handles, ncol=4, loc="upper center", bbox_to_anchor=(0.5, 0.995),
               frameon=False, columnspacing=0.55, handlelength=1.15, handletextpad=0.3,
               borderaxespad=0.1, borderpad=0, labelspacing=0.35)
    return fig


def main():
    parser = output_parser(12)
    parser.add_argument("--unmarked", action="store_true", help="Alias for the default unmarked output")
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    families = {"Numba_CPU": ("cpu_seq", "cpu_replic"), "Numba_GPU": ("numba_gpu", "gpu_replic"),
                "JAX_GPU": ("jax", "jax_replic"), "MCMC_IR_GPU": ("mlir", "mlir_replic")}
    speedups, rendering = read_tables(12, args.data_dir, "throughput-speedups", "throughput-rendering")
    matrix = {r["workload"]: dict(workload=r["workload"], amara_best=float(r["single_chain_msps"]),
                                   replication=float(r["replication_factor"]))
              for r in speedups}
    for row in rendering:
        values = matrix[row["workload"]]
        first, replicated = families[row["family"]]
        values[first] = float(row["first_endpoint_msps"])
        values[replicated] = float(row["replicated_endpoint_msps"])
        if row["family"] == "Numba_CPU":
            values["cpu_chr"] = float(row["chromatic_endpoint_msps"])
    fig = plot_paper([matrix[name] for name in WORKLOADS], "best")
    export(fig, args.output, "eval-throughput", 90, 100/3)


if __name__ == "__main__":
    main()
