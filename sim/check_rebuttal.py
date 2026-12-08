"""Compare a completed AE run against an archived rebuttal result directory."""
import argparse
import json
import re
from math import isclose
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("reference", type=Path, help="contains sim.log and snapshot/rtl_assignment.json")
p.add_argument("run", type=Path, help="completed and analyzed Verilator output directory")
p.add_argument("log", type=Path, help="Verilator build and simulation log")
a = p.parse_args()
ref_log = (a.reference/"sim.log").read_text()
sim_log = a.log.read_text()
sweeps = r"^Sweep (\d+) finished at cycle (\d+)$"
ref_cycles = re.findall(sweeps, ref_log, re.M)
cycles_ok = bool(ref_cycles) and ref_cycles == re.findall(sweeps, sim_log, re.M)
mc = r"^\[MC Summary\] (.*)$"
ref_mc = re.findall(mc, ref_log, re.M)
mc_ok = ref_mc == re.findall(mc, sim_log, re.M)
memory_ok = True
units = re.findall(r"^\[EU results\] samples=(\d+) gl_requests=(\d+) gl_wait=(\d+) ll_requests=(\d+) ll_wait=(\d+)$", sim_log, re.M)
for name, offset in (("GLMEM", 1), ("LLMEM", 3)):
    summaries = re.findall(r"\[" + name + r" Wait Summary\] total_req=(\d+) avg_wait=([0-9.eE+-]+)", ref_log)
    if not summaries:
        continue
    count = sum(int(unit[offset]) for unit in units)
    wait = sum(int(unit[offset + 1]) for unit in units)
    ref_count, ref_average = summaries[-1]
    matches = bool(units) and count == int(ref_count) and isclose(
        wait / count if count else 0.0, float(ref_average), rel_tol=5e-6, abs_tol=1e-9)
    print(f"{name} request count and mean wait match: {matches} ({count} requests)")
    memory_ok &= matches
words_path = a.reference / "snapshot/initialized_words.json"
if words_path.is_file():
    word_count = 0
    for bank, expected_words in json.loads(words_path.read_text()).items():
        tokens = (a.run / bank).read_text().split()[:len(expected_words)]
        words = [int(token, 16) for token in tokens]
        if words != expected_words:
            raise SystemExit(f"{bank}: final SRAM words differ from the fixed-input VCS snapshot")
        word_count += len(words)
    print(f"Initialized SRAM words match: {word_count}")
expected = json.loads((a.reference/"snapshot/rtl_assignment.json").read_text())
actual = json.loads((a.run/"rtl_assignment.json").read_text())
different = sum(expected.get(k) != actual.get(k) for k in expected.keys() | actual.keys())
print(f"Sweep cycles match: {cycles_ok} ({len(ref_cycles)} reference sweeps)")
if ref_mc:
    print(f"Broadcast counters match: {mc_ok}")
print(f"Final assignment: {different} differing variables ({len(expected)} reference variables)")
raise SystemExit(0 if cycles_ok and mc_ok and memory_ok and expected and not different else 1)
