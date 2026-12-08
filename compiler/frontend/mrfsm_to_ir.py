#!/usr/bin/env python3
"""
Generate MRF stereo-matching GGIR from image pair in app/mrf_sm.

Differences from mesh_to_ir:
- Variable (i, j) maps to left image pixel (i, j)
- Grid shape is h * (w - L) to avoid out-of-bound access for j + label
- Pairwise factor can be Potts/Lin/Quad (generate three GGIR files)
- Each variable has a unary data factor, emitted as:
	1 Assign $
	-D(L) v0 v1 ...
  where vk is RGB Euclidean distance between left(i, j) and right(i, j + k)

Usage:
	python mrfsm_to_ir.py <image_name> <label_num> [output_dir]

Example:
	python mrfsm_to_ir.py barn2_resized 8
	# reads app/mrf_sm/barn2_resized_l.(png|ppm) and app/mrf_sm/barn2_resized_r.(png|ppm)
"""

from __future__ import annotations

import math
import os
import struct
import sys
import zlib


CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(CURRENT_DIR, "../.."))
MRF_SM_DIR = os.path.join(REPO_ROOT, "app", "mrf_sm")


def node_index(i: int, j: int, width: int) -> int:
	return i * width + j


def four_neighbors(i: int, j: int, h: int, w: int) -> list[tuple[int, int]]:
	neighbors: list[tuple[int, int]] = []
	if i > 0:
		neighbors.append((i - 1, j))
	if i < h - 1:
		neighbors.append((i + 1, j))
	if j > 0:
		neighbors.append((i, j - 1))
	if j < w - 1:
		neighbors.append((i, j + 1))
	return neighbors


def _paeth_predictor(a: int, b: int, c: int) -> int:
	p = a + b - c
	pa = abs(p - a)
	pb = abs(p - b)
	pc = abs(p - c)
	if pa <= pb and pa <= pc:
		return a
	if pb <= pc:
		return b
	return c


def _defilter_scanlines(raw: bytes, h: int, stride: int) -> list[bytes]:
	rows: list[bytes] = []
	bpp_for_filter = 1
	pos = 0

	for _ in range(h):
		ftype = raw[pos]
		pos += 1
		cur = bytearray(raw[pos : pos + stride])
		pos += stride

		prev = rows[-1] if rows else b"\x00" * stride

		if ftype == 0:
			pass
		elif ftype == 1:
			for i in range(stride):
				left = cur[i - bpp_for_filter] if i >= bpp_for_filter else 0
				cur[i] = (cur[i] + left) & 0xFF
		elif ftype == 2:
			for i in range(stride):
				cur[i] = (cur[i] + prev[i]) & 0xFF
		elif ftype == 3:
			for i in range(stride):
				left = cur[i - bpp_for_filter] if i >= bpp_for_filter else 0
				up = prev[i]
				cur[i] = (cur[i] + ((left + up) // 2)) & 0xFF
		elif ftype == 4:
			for i in range(stride):
				left = cur[i - bpp_for_filter] if i >= bpp_for_filter else 0
				up = prev[i]
				up_left = prev[i - bpp_for_filter] if i >= bpp_for_filter else 0
				cur[i] = (cur[i] + _paeth_predictor(left, up, up_left)) & 0xFF
		else:
			raise ValueError(f"Unsupported PNG filter type: {ftype}")

		rows.append(bytes(cur))

	return rows


def _read_ppm_token(blob: bytes, pos: int) -> tuple[bytes, int]:
	n = len(blob)
	while pos < n:
		ch = blob[pos]
		if ch in b" \t\r\n":
			pos += 1
			continue
		if ch == ord("#"):
			while pos < n and blob[pos] != ord("\n"):
				pos += 1
			continue
		break

	if pos >= n:
		raise ValueError("Unexpected EOF while reading PPM header")

	start = pos
	while pos < n and blob[pos] not in b" \t\r\n#":
		pos += 1
	return blob[start:pos], pos


def _load_rgb_ppm(blob: bytes, path: str) -> tuple[list[list[tuple[int, int, int]]], int, int]:
	magic, pos = _read_ppm_token(blob, 0)
	if magic not in (b"P6", b"P3"):
		raise ValueError(f"Unsupported PPM magic {magic!r} in {path}")

	width_tok, pos = _read_ppm_token(blob, pos)
	height_tok, pos = _read_ppm_token(blob, pos)
	maxval_tok, pos = _read_ppm_token(blob, pos)

	width = int(width_tok)
	height = int(height_tok)
	maxval = int(maxval_tok)
	if width <= 0 or height <= 0:
		raise ValueError(f"Invalid PPM size in {path}: {width}x{height}")
	if maxval <= 0 or maxval > 255:
		raise ValueError(f"Unsupported PPM maxval {maxval} in {path}, expected 1..255")

	if magic == b"P6":
		# P6 uses binary payload after header separator whitespace/comments.
		n = len(blob)
		while pos < n:
			ch = blob[pos]
			if ch in b" \t\r\n":
				pos += 1
				continue
			if ch == ord("#"):
				while pos < n and blob[pos] != ord("\n"):
					pos += 1
				continue
			break

		expected = width * height * 3
		payload = blob[pos : pos + expected]
		if len(payload) != expected:
			raise ValueError(
				f"Invalid PPM pixel payload in {path}: expected {expected} bytes, got {len(payload)}"
			)

		data: list[list[tuple[int, int, int]]] = []
		p = 0
		for _ in range(height):
			row: list[tuple[int, int, int]] = []
			for _ in range(width):
				r = payload[p]
				g = payload[p + 1]
				b = payload[p + 2]
				row.append((r, g, b))
				p += 3
			data.append(row)
		return data, height, width

	# P3 ASCII payload.
	vals: list[int] = []
	target = width * height * 3
	while len(vals) < target:
		tok, pos = _read_ppm_token(blob, pos)
		vals.append(int(tok))

	data = []
	p = 0
	for _ in range(height):
		row = []
		for _ in range(width):
			r = vals[p]
			g = vals[p + 1]
			b = vals[p + 2]
			if r < 0 or r > maxval or g < 0 or g > maxval or b < 0 or b > maxval:
				raise ValueError(f"PPM sample out of range in {path}")
			if maxval != 255:
				r = int(round((r * 255.0) / maxval))
				g = int(round((g * 255.0) / maxval))
				b = int(round((b * 255.0) / maxval))
			row.append((r, g, b))
			p += 3
		data.append(row)

	return data, height, width


def load_rgb_image(path: str) -> tuple[list[list[tuple[int, int, int]]], int, int]:
	with open(path, "rb") as f:
		blob = f.read()

	png_sig = b"\x89PNG\r\n\x1a\n"
	if blob.startswith(png_sig):
		pos = len(png_sig)
		width = 0
		height = 0
		bit_depth = 0
		color_type = 0
		interlace_method = 0
		idat_parts: list[bytes] = []

		while pos + 8 <= len(blob):
			length = struct.unpack(">I", blob[pos : pos + 4])[0]
			pos += 4
			ctype = blob[pos : pos + 4]
			pos += 4
			cdata = blob[pos : pos + length]
			pos += length
			pos += 4  # crc

			if ctype == b"IHDR":
				width, height, bit_depth, color_type, _comp, _flt, interlace_method = struct.unpack(
					">IIBBBBB", cdata
				)
			elif ctype == b"IDAT":
				idat_parts.append(cdata)
			elif ctype == b"IEND":
				break

		if width <= 0 or height <= 0:
			raise ValueError(f"Invalid PNG size in {path}")
		if bit_depth != 8:
			raise ValueError(f"Unsupported PNG bit depth {bit_depth} in {path}, expected 8")
		if interlace_method != 0:
			raise ValueError(f"Interlaced PNG is unsupported in {path}")

		if color_type == 2:
			channels = 3
		elif color_type == 6:
			channels = 4
		else:
			raise ValueError(f"Unsupported PNG color type {color_type} in {path}")

		raw = zlib.decompress(b"".join(idat_parts))
		stride = width * channels
		rows = _defilter_scanlines(raw, height, stride)

		data: list[list[tuple[int, int, int]]] = []
		for row in rows:
			out_row: list[tuple[int, int, int]] = []
			for j in range(width):
				base = j * channels
				r = row[base]
				g = row[base + 1]
				b = row[base + 2]
				out_row.append((r, g, b))
			data.append(out_row)

		return data, height, width

	if blob.startswith(b"P6") or blob.startswith(b"P3"):
		return _load_rgb_ppm(blob, path)

	raise ValueError(f"Unsupported image format (expected PNG or PPM): {path}")


def _find_image_path(image_name: str, side_suffix: str) -> str:
	candidates = [
		os.path.join(MRF_SM_DIR, f"{image_name}_{side_suffix}.png"),
		os.path.join(MRF_SM_DIR, f"{image_name}_{side_suffix}.ppm"),
	]
	for p in candidates:
		if os.path.exists(p):
			return p
	raise FileNotFoundError(
		f"image not found for {image_name}_{side_suffix} with supported extensions: .png, .ppm"
	)


def rgb_l2(a: tuple[int, int, int], b: tuple[int, int, int]) -> float:
	dr = a[0] - b[0]
	dg = a[1] - b[1]
	db = a[2] - b[2]
	return math.sqrt(dr * dr + dg * dg + db * db)


def format_data_values(values: list[float]) -> str:
	return " ".join(f"{v:.6f}" for v in values)


def generate_mrfsm_ggir(
	left_img: list[list[tuple[int, int, int]]],
	right_img: list[list[tuple[int, int, int]]],
	h: int,
	w: int,
	label_num: int,
	pairwise_name: str,
) -> str:
	lines: list[str] = []
	grid_w = w - label_num

	for i in range(h):
		for j in range(grid_w):
			cur = node_index(i, j, grid_w)
			lines.append(f"VP({cur}) {label_num} +")

			# Unary data factor: don't write as left_img[i][j] and right_img[i][j+l]!
			data_vals = [
				rgb_l2(left_img[i][j+l], right_img[i][j])/5
				for l in range(label_num)
			]
			lines.append("1 Assign $")
			lines.append(f"-D({label_num}) {format_data_values(data_vals)}")

			# Smoothness factors with selected pairwise model.
			for ni, nj in four_neighbors(i, j, h, grid_w):
				nbr = node_index(ni, nj, grid_w)
				if pairwise_name == 'Potts':
					lines.append(f"2 {pairwise_name}(1) {nbr} $")
				else:
					lines.append(f"2 {pairwise_name} {nbr} $")

	return "\n".join(lines)


def parse_args(argv: list[str]) -> tuple[str, int, str]:
	if len(argv) < 3 or len(argv) > 4:
		print("Usage: python mrfsm_to_ir.py <image_name> <label_num> [output_dir]")
		sys.exit(1)

	image_name = argv[1]
	try:
		label_num = int(argv[2])
	except ValueError:
		print("Error: label_num must be an integer")
		sys.exit(1)

	if label_num <= 0:
		print("Error: label_num must be > 0")
		sys.exit(1)

	if len(argv) == 4:
		output_dir = argv[3]
	else:
		output_dir = os.path.join(CURRENT_DIR, "../frontend_gen")

	return image_name, label_num, output_dir


def main() -> None:
	image_name, label_num, output_dir = parse_args(sys.argv)

	try:
		left_path = _find_image_path(image_name, "l")
		right_path = _find_image_path(image_name, "r")
	except FileNotFoundError as e:
		print(f"Error: {e}")
		sys.exit(1)

	left_img, lh, lw = load_rgb_image(left_path)
	right_img, rh, rw = load_rgb_image(right_path)

	if lh != rh or lw != rw:
		print("Error: left/right image sizes do not match")
		sys.exit(1)

	if lw - label_num <= 0:
		print(f"Error: image width ({lw}) must be > label_num ({label_num})")
		sys.exit(1)

	os.makedirs(output_dir, exist_ok=True)

	pairwise_types = ("Potts", "Lin", "Quad")
	generated_files: list[str] = []

	for pairwise in pairwise_types:
		out_name = f"mrfsm_{image_name}_l{label_num}_{pairwise.lower()}.ggir"
		out_path = os.path.join(output_dir, out_name)
		ggir = generate_mrfsm_ggir(
			left_img=left_img,
			right_img=right_img,
			h=lh,
			w=lw,
			label_num=label_num,
			pairwise_name=pairwise,
		)
		with open(out_path, "w") as f:
			f.write(ggir)
		generated_files.append(out_path)

	grid_w = lw - label_num
	num_nodes = lh * grid_w
	num_undirected_edges = (lh * (grid_w - 1)) + ((lh - 1) * grid_w)

	print("Generated files:")
	for p in generated_files:
		print(f"  {p}")
	print(
		f"image={image_name}, labels={label_num}, "
		f"grid={lh}x{grid_w}, nodes={num_nodes}, undirected_edges={num_undirected_edges}"
	)


if __name__ == "__main__":
	main()
