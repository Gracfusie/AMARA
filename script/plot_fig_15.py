"""Rebuttal combine_05_2.py composition, with both source panels redrawn."""
import io
from pypdf import PageObject, PdfReader, PdfWriter, Transformation
from pypdf.generic import RectangleObject
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).with_name("tools.pyz")))

from rebuttal import scheduling, sensitivity
from figure_csv import read_tables
from rebuttal.style import figure, plot_args, pdf_page, plt


def main():
    args = plot_args(15)
    path = args.output
    scheduling_rows, sensitivity_rows = read_tables(15, args.data_dir, "scheduling", "sensitivity")
    upper = pdf_page(scheduling.draw(scheduling_rows))
    rows = []
    for r in sensitivity_rows:
        family = "GSet" if r["case"].startswith("G") else r["case"].split("-")[0]
        rows.append(dict(r, family=family, status="passed", plotted_throughput_msps=r["msps"],
                         method={"broadcast": "broadcast2_direct", "metis": "metis_legacy"}[r["method"]],
                         partition_cut_ratio=str(int(r["cut_edges"]) / int(r["edges"]))))
    if len(rows) != 162:
        raise ValueError("The full Fig. 15(b) requires 162 measurements")
    for row in rows:
        row["plotted_throughput_msps"] = float(row["plotted_throughput_msps"])
    lower = pdf_page(sensitivity.draw(rows))
    for box in ("mediabox", "cropbox", "trimbox", "bleedbox", "artbox"):
        setattr(lower, box, RectangleObject((0, 0, 90*72/25.4, 34*72/25.4)))
    # The original composer reads the exported, rounded page boxes of panel (b).
    panel_pdf = io.BytesIO()
    panel_writer = PdfWriter()
    panel_writer.add_page(lower)
    panel_writer.write(panel_pdf)
    pages = [upper, PdfReader(panel_pdf).pages[0]]
    width = float(pages[0].mediabox.width)
    assert all(abs(float(page.mediabox.width)-width) < 1e-5 for page in pages)
    assert all(not page.rotation for page in pages)
    heights = [float(page.mediabox.height) for page in pages]
    height = sum(heights)
    combined = PageObject.create_blank_page(width=width, height=height)
    # Labels use existing source margins; no extra label bands are added.
    for page, y in zip(pages, [heights[1], 0]):
        combined.merge_transformed_page(page, Transformation().translate(ty=y))
    fig = figure(height*25.4/72, width*25.4/72)
    label_offset = 2 * 72 / 25.4
    for label, y in [('(a)', height-label_offset), ('(b)', heights[1]-label_offset)]:
        fig.text(2*72/25.4/width, y/height, label, fontsize=7,
                 ha='left', va='center')
    overlay = io.BytesIO()
    fig.savefig(overlay, format='pdf', transparent=True)
    plt.close(fig)
    overlay.seek(0)
    combined.merge_page(PdfReader(overlay).pages[0])
    for name in ['mediabox','cropbox','trimbox','bleedbox','artbox']:
        setattr(combined, name, RectangleObject((0,0,width,height)))
    writer = PdfWriter()
    writer.add_page(combined)
    writer.add_metadata({'/Title':'05-2 Scheduling and graph sensitivity'})
    writer.write(path)


if __name__ == "__main__":
    main()
