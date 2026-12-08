"""Output power (mW) and area (mm²) for EU, SU, Network and the full Table I total."""
import argparse
import csv
import re
import sys
from decimal import Decimal
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("area_report", type=Path)
parser.add_argument("power_report", type=Path)
parser.add_argument("--memory", type=Path,
                    default=Path(__file__).resolve().parents[1] / "out/report/table1-memory.csv",
                    help="published Table I memory component values")
args = parser.parse_args()
area = args.area_report.read_text()
power = args.power_report.read_text()
top = "GGG_top_B32_GLMEM_ADDR_W12_GLMEM_SUB_NUM16"
for report in (area, power):
    if not re.search(r"^Design\s*:\s*" + top + r"\s*$", report, re.M):
        parser.error("expected the B=32 broadcast design in both reports")
if "Dynamic Power Units = 1mW" not in power:
    parser.error("expected mW in the hierarchy power report")

instances = [f"gen_block[{b}].inst_{kind}"
             for b in range(32) for kind in ("cu", "su", "rg", "sort")]
instances.extend(["inst_mc", "inst_top_scheduler"])
area_values = {}
power_values = {}
for line in area.splitlines():
    fields = line.split()
    if fields and fields[0] in instances:
        area_values[fields[0]] = Decimal(fields[1])
for line in power.splitlines():
    fields = line.split()
    if fields and fields[0] in instances:
        power_values[fields[0]] = Decimal(fields[-2])
if set(area_values) != set(instances) or set(power_values) != set(instances):
    parser.error("missing a required top-level instance")
area_total = Decimal(re.search(r"^Total cell area:\s+([\d.]+)", area, re.M)[1])
power_total = Decimal(re.search(r"^" + top + r"[ \t]+([0-9.eE+ \t-]+)$", power, re.M)[1].split()[-2])
with args.memory.open(newline="") as handle:
    memory_rows = list(csv.DictReader(handle))
if sorted(row["Component"] for row in memory_rows) != ["D& I Memory", "Label Memory", "URNG Module"]:
    parser.error("expected one row for each published Table I memory component")
memory_power = sum(Decimal(row["Power_mW"]) for row in memory_rows)
memory_area = sum(Decimal(row["Area_mm2"]) for row in memory_rows)

# The library area is treated as µm². Keep full precision until CSV formatting.
units_per_mm2 = Decimal(1000000)
rows = []
area_left, power_left = area_total, power_total
for suffixes in ((".inst_cu",), (".inst_su", ".inst_rg")):
    keys = [k for k in instances if k.endswith(suffixes)]
    cell_area = sum(area_values[k] for k in keys)
    total_power = sum(power_values[k] for k in keys)
    rows.append((total_power, cell_area / units_per_mm2))
    area_left -= cell_area
    power_left -= total_power
rows.append((power_left, area_left / units_per_mm2))
rows.append((power_total + memory_power, area_total / units_per_mm2 + memory_area))

writer = csv.writer(sys.stdout, lineterminator="\n")
writer.writerow(["Power (mW)", "Area (mm^2)"])
for power_mw, area_mm2 in rows:
    writer.writerow([f"{power_mw:.3f}", f"{area_mm2:.6f}"])
