#!/usr/bin/env python3
"""
build.py -- make the modified firmware from the official update file.

Usage: python3 build.py Rev2_Main_1.2.5.0.0.syx [--without FEATURE ...] [-o FOLDER]

Needs only Python 3.9 or later. Writes rev2_custom.syx, the file to send to the synth, plus
files for the checks: rev2_custom.ldr (SHARC boot stream) and a listing per effect.
"""

import argparse
import os
import sys

from rev2fw import firmware, safety, stock


def main():
	"""
	Build, run the safety checks and only then write the files.

	A build that fails a check is never written, so it cannot be flashed by mistake.
	"""
	ap = argparse.ArgumentParser(description="Build modified Prophet Rev2 firmware.",
		epilog="features: " + "; ".join("%s = %s" % item for item in firmware.OPTIONAL.items()))
	ap.add_argument("stock", help="the official %s" % stock.FILE_NAME)
	ap.add_argument("--without", nargs="+", default=[], choices=firmware.OPTIONAL, metavar="FEATURE",
		help="leave out: " + ", ".join(firmware.OPTIONAL))
	ap.add_argument("-o", "--output", default="out", help="folder for the results (default: out)")
	args = ap.parse_args()

	image = stock.load(args.stock)
	build = firmware.Build(image, set(firmware.OPTIONAL) - set(args.without))
	results = safety.check(build.image, image)
	for name, ok in results:
		print("%-4s %s" % ("ok" if ok else "FAIL", name))
	if not all(ok for _, ok in results):
		sys.exit("Not written: this build failed a safety check.")

	os.makedirs(args.output, exist_ok=True)
	base = os.path.join(args.output, "rev2_custom")
	with open(base + ".syx", "wb") as fh:
		fh.write(build.file)
	with open(base + ".ldr", "wb") as fh:
		fh.write(build.stream)
	for name, listing in build.listings.items():
		with open(os.path.join(args.output, name + ".lst"), "w") as fh:
			fh.writelines("%x %s\n" % line for line in listing)
	print("\n%s.syx\nSHA-256 %s\noptional features: %s" % (base, build.sha256, ", ".join(build.features) or "none"))
	print(build.verdict())


if __name__ == "__main__":
	main()
