#!/usr/bin/env python3
"""
test_format.py -- check the update file format and the SHARC packing on the official file.

Exists because everything else rests on these two: if stock survives being taken apart and
put together again without a single changed byte, both are understood completely.

Usage: python3 test_format.py <official.syx>
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(HERE, "..")]
from rev2fw import sharc_program, stock, syx


def main():
	"""
	Round trips, plus proof that damage is noticed.

	The damaged copy has one flipped bit in the middle.
	"""
	image = stock.load(sys.argv[1])
	with open(sys.argv[1], "rb") as fh:
		original = fh.read()
	assert syx.encode(image) == original
	damaged = bytearray(original)
	damaged[600000] ^= 1
	try:
		syx.decode(bytes(damaged))
	except syx.FormatError:
		pass
	else:
		raise AssertionError("damage was not noticed")
	program = sharc_program.unpack(sharc_program.stock_stream(image))
	assert sharc_program.unpack(sharc_program.make_stream(image, program)) == program
	print("format and SHARC packing: ok")


if __name__ == "__main__":
	main()
