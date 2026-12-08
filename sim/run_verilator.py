"""Run the artifact's RTL on compiled memory images and export its final memories."""
import argparse
import hashlib
from pathlib import Path
import json
import os
import re
import shutil
import sys
import sysconfig
import subprocess

root = Path(__file__).resolve().parents[1]
p = argparse.ArgumentParser(description=__doc__)
p.add_argument("--uniform-file", type=Path, help="repeat a fixed 256-byte test stimulus")
p.add_argument("--hex", required=True, type=Path)
p.add_argument("--metadata", required=True, type=Path)
p.add_argument("--out", required=True, type=Path)
p.add_argument("--memory", choices=["baseline", "compact", "broadcast"], required=True)
wheel = Path(sysconfig.get_path("purelib")) / "verilator/bin/verilator"
p.add_argument("--verilator", default=os.environ.get("VERILATOR") or shutil.which("verilator")
               or (str(wheel) if wheel.is_file() else "verilator"))
p.add_argument("--profile-labels", action="store_true", help="count owner writes and shared-update handshakes")
p.add_argument("--compile-only", action="store_true")
p.add_argument("--jobs", type=int, default=4)
p.add_argument("plusargs", nargs="*")
a = p.parse_args()
images = a.hex.resolve(strict=True)
meta = a.metadata.read_text()
defines = ["-DAE_LABEL_PROFILE"] if a.profile_labels else []
if a.uniform_file:
    defines.extend(["-DAE_FIXED_UNIFORM", "-I" + str(root / "sim")])
    a.plusargs.append("+UNIFORM_FILE=" + str(a.uniform_file.resolve(strict=True)))
for field, macro in [("Blocks", "PARTITION"), ("Phases", "PHASE_NUMBER")]:
    match = re.search(rf"^Total {field}:\s*([1-9]\d*)\s*$", meta, re.M)
    if not match:
        p.error(f"Missing Total {field} in metadata")
    if field == "Blocks":
        defines.append(f"-D{macro}={match[1]}")
    else:
        a.plusargs.append(f"+PHASE_COUNT={match[1]}")
blocks = int(re.search(r"^Total Blocks:\s*(\d+)", meta, re.M)[1])
required = []
for b in range(blocks):
    for u in range(4):
        required += [f"instrmem_block{b}_unit{u}.hex", f"llmem_block{b}_submem{u}.hex"]
        required += [f"datamem_block{b}_unit{u}_{n}.hex" for n in range(2)]
        required.append(f"dttmem_block{b}_submem{u}.hex")
if a.memory == "broadcast":
    required += ["mc_subscribers.hex", "mc_owner_phase.hex", *(f"mc_reverse_{b}.hex" for b in range(blocks))]
else:
    required += [f"glmem_submem{n}.hex" for n in range(16)]
for filename in required:
    if not (images / filename).is_file():
        p.error(f"Missing memory image: {images / filename}")
label_map = a.metadata.parent / "label_init.tmp"
if label_map.is_file():
    layout = label_map.read_text()
    width = re.search(r"^GLMEM_ADDR_BITS (\d+)$", layout, re.M)
    if width:
        defines.append(f"-DAE_GLOBAL_ADDR_BITS={int(width[1])}")
    if "DIRECT_ADDRESS_ISA_BITS 21" in layout.splitlines():
        defines.append("-DAMARA_WIDE_ADDRESS")
    elif width and int(width[1]) != 12:
        p.error("Current RTL requires direct-address instructions for a wider global address")
    mode = re.search(r"^NEW_LMEM_ENABLE (\d+)", layout, re.M)
    if mode and (mode[1] == "1") != (a.memory in ("compact", "broadcast")):
        p.error("Selected memory format disagrees with label_init.tmp")
if a.memory in ("compact", "broadcast"):
    defines.append("-DNEW_LMEM")
if a.memory == "broadcast":
    defines += ["-DFIRST_READ_MC", "-DMC_SLOTS=4", "-DMC_RXDEPTH=4"]
if (images / "mc_subscribers.hex").exists() != (a.memory == "broadcast"):
    p.error("Broadcast mode and route images must agree")
out = a.out.resolve()
out.mkdir(parents=True, exist_ok=False)
sources = [s for s in (root/"src/filelist.f").read_text().splitlines()
           if s.strip() and not s.startswith(("//", "sim/"))]
rtl_hash = hashlib.sha256()
for source in sources:
    rtl_hash.update(source.encode() + b"\0" + (root / source).read_bytes())
makeflags = "CFG_CXXFLAGS_PCH_I=-include"
if os.environ.get("CXX"):
    compiler = os.environ["CXX"]
    makeflags += f" CXX={compiler} LINK={compiler}"
cmd = [a.verilator, "--cc", "--exe", "--build", "-j", str(a.jobs), "-CFLAGS", "-std=c++17",
       "--Mdir", str(out/"obj"), "--timescale", "1ns/1ns", "--top-module", "ae_tb", "-Wno-fatal",
       "-LDFLAGS", "-pthread", "-MAKEFLAGS", makeflags, "-DSIM", f'-DAE_IMAGES="{images}/"', *defines, *(str(root / src) for src in sources), str(root/"sim/ae_tb.sv"), str(root/"sim/ae_main.cpp")]
binary = out / "obj/Vae_tb"
if os.environ.get("AMARA_BUILD_CACHE"):
    sys.path.insert(0, str(root / "script/tools.pyz"))
    from generate.build_cache import cached, file_hash, tool_version

    # One executable can load different images with the same elaboration parameters.
    (out / "images").symlink_to(images, target_is_directory=True)
    cmd[cmd.index(f'-DAE_IMAGES="{images}/"')] = '-DAE_IMAGES="images/"'
    files = [root / "sim/ae_tb.sv", root / "sim/ae_main.cpp"]
    if a.uniform_file:
        files.append(root / "sim/fixed_uniform.svh")
    files.extend(sorted((root / "src").rglob("*.svh")))
    identity = [file_hash(__file__), rtl_hash.hexdigest(), [file_hash(f) for f in files], defines, makeflags,
                tool_version(a.verilator), tool_version(os.environ.get("CXX", "c++"))]

    def build(directory):
        cmd[cmd.index("--Mdir")+1] = str(directory / "obj")
        subprocess.run(cmd, cwd=root, check=True)
        (directory / "obj/Vae_tb").rename(directory / "Vae_tb")
        shutil.rmtree(directory / "obj")

    binary = cached("ae_tb", identity, build) / "Vae_tb"
else:
    subprocess.run(cmd, cwd=root, check=True)
if a.compile_only:
    sys.exit(0)
subprocess.run([binary, *a.plusargs], cwd=out, check=True)
(out / "simulation.json").write_text(json.dumps({"memory": a.memory, "blocks": blocks,
    "simulator": "Verilator", "rtl_sha256": rtl_hash.hexdigest(), "runtime_arguments": a.plusargs}, indent=2) + "\n")
