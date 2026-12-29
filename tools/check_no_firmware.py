#!/usr/bin/env python3
"""
check_no_firmware.py -- make sure this folder contains nothing of the official firmware.

Usage: python3 tools/check_no_firmware.py <official.syx> [folder]     (default: this repository)

Looks at every file, whatever its name, for pieces of the update file, the PIC32 image or the
unpacked SHARC program: as raw bytes, as hex numbers written out in text, and as disassembly.
It cannot recognise decompiled code. Files that git would ignore are reported too, so delete
your build folders first. Exit status 0 = clean.
"""

import os
import re
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path[:0] = [ROOT]
from rev2fw import sharc_program, stock

RAW = 24                # bytes in a row that count as copied
TEXT = 20               # the same for hex numbers in text; short excerpts to check a patch are fine
SKIP = {".git", "__pycache__", ".venv", "venv"}


def pieces(data, size, step):
	"""
	All pieces of a given size, except monotonous ones.

	Runs of a few repeated values occur everywhere and prove nothing.
	"""
	return {p for p in (data[i:i + size] for i in range(0, len(data) - size + 1, step)) if len(set(p)) > 8}


def numbers(text):
	"""
	The hex numbers in a text, as bytes in the order they would have in memory.

	Both processors store the low byte first.
	"""
	out = bytearray()
	for digits in re.findall(r"(?:0x|\b)([0-9a-fA-F]{8}|[0-9a-fA-F]{4}|[0-9a-fA-F]{2})\b", text):
		out += bytes.fromhex(digits)[::-1]
	return bytes(out)


def main():
	"""
	Scan every file and list what was found.

	Any window of RAW + 3 copied bytes contains one that starts on a multiple of 4, so the
	known pieces are only collected there and the files are searched at every position.
	"""
	if len(sys.argv) < 2:
		sys.exit(__doc__)
	image = stock.load(sys.argv[1])
	with open(sys.argv[1], "rb") as fh:
		sources = [fh.read(), image, sharc_program.unpack(sharc_program.stock_stream(image))]
	raw = set().union(*(pieces(s, RAW, 4) for s in sources))
	written = set().union(*(pieces(s, TEXT, 2) for s in sources[1:]))
	bad = count = 0
	for folder, names, files in os.walk(sys.argv[2] if len(sys.argv) > 2 else ROOT):
		names[:] = [n for n in names if n not in SKIP]
		for name in files:
			path = os.path.join(folder, name)
			with open(path, "rb") as fh:
				data = fh.read()
			count += 1
			why = []
			if name.lower().endswith((".syx", ".ldr", ".bin", ".gpr")):
				why.append("firmware file type")
			if any(data[i:i + RAW] in raw for i in range(len(data) - RAW + 1)):
				why.append("contains firmware bytes")
			hexed = numbers(data.decode("latin1"))
			if any(hexed[i:i + TEXT] in written for i in range(len(hexed) - TEXT + 1)):
				why.append("contains firmware written out as numbers")
			if len(re.findall(r"^sw:[0-9a-f]{8}  |^(?:0x)?9d0[0-9a-f]{5}  ", data.decode("latin1"), re.M)) > 20:
				why.append("contains a disassembly")
			if why:
				bad += 1
				print("FOUND %s: %s" % (path, ", ".join(why)))
	print("%d files checked, %d with firmware in them" % (count, bad))
	return 1 if bad else 0


if __name__ == "__main__":
	sys.exit(main())
