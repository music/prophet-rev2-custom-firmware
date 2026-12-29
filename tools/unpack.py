#!/usr/bin/env python3
"""
unpack.py -- write the parts of the official firmware to a folder, for study.

Usage: python3 tools/unpack.py <update.syx> <folder>

  image.bin           the 1 MB PIC32 flash image; load it at 0x9d000000
  sharc.ldr           the SHARC's boot stream, which Ghidra's SHARC extension can import
  sharc_program.bin   the unpacked SHARC program

These files are Sequential's copyrighted code. Never commit or share them.
"""

import os
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")]
from rev2fw import sharc_program, stock


def main():
	"""
	Write the three files.

	Only the official file is accepted, because the addresses belong to it.
	"""
	if len(sys.argv) != 3:
		sys.exit(__doc__)
	image = stock.load(sys.argv[1])
	stream = sharc_program.stock_stream(image)
	os.makedirs(sys.argv[2], exist_ok=True)
	for name, data in (("image.bin", image), ("sharc.ldr", stream), ("sharc_program.bin", sharc_program.unpack(stream))):
		with open(os.path.join(sys.argv[2], name), "wb") as fh:
			fh.write(data)
		print("%-18s %7d bytes" % (name, len(data)))


if __name__ == "__main__":
	main()
