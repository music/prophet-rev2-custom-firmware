#!/usr/bin/env python3
"""
judge_matrix.py -- check the widened modulation destination arrays.

Every voice must own 58 separate cells, the two buffers must swap, the clear loop must cover
exactly one buffer, and adding a modulation must land in the right cell.

Usage: python3 judge_matrix.py <output of EmulateMatrix.java>
"""

import sys

ARRAYS, SIZE, VOICES = (0xB6840, 0xB6BE0), 58, 16


def main():
	"""
	Follow the emulator output line by line.

	The first mistake stops the script with an error that names the line.
	"""
	passes = cells = 0
	with open(sys.argv[1]) as fh:
		for line in fh:
			p = line.split()
			if p[0] == "FLAG":
				write, read = ([int(x, 16) for x in p[at:at + VOICES]] for at in (5, 22))
				for start in (write, read):
					assert start == [start[0] + SIZE * v for v in range(VOICES)], line
				assert sorted((write[0], read[0])) == sorted(ARRAYS), line
				passes += 1
			elif p[0] == "CLEARED":
				assert int(p[1]) == VOICES * SIZE and int(p[2], 16) == write[0], line
			elif p[0] == "ADD":
				voice, destination = int(p[1]), int(p[2])
				assert int(p[3], 16) == write[0] + voice * SIZE + destination and p[4:] == ["0", "0.25"], line
				cells += 1
	assert passes == 2 and cells == 2 * VOICES * 11, (passes, cells)
	print("ok   %d additions landed in the right cells of both buffers" % cells)


if __name__ == "__main__":
	main()
