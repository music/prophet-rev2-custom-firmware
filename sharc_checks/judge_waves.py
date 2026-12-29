#!/usr/bin/env python3
"""
judge_waves.py -- compare the emulated LFO shapes with the design and with stock.

The design is written out here again, not taken from rev2fw/lfo_shape.py, so a slip there
shows up as a failure.

Usage: python3 judge_waves.py <param output> <split output> <stock output>     (from EmulateWaves.java)
"""

import math
import sys
from collections import defaultdict

HALF, TOP = 1 << 26, (1 << 27) - 1
RESULTS = []


def check(name, ok):
	"""
	Print one verdict and remember it.

	All checks run even after a failure.
	"""
	print("%-4s %s" % ("ok" if ok else "FAIL", name))
	RESULTS.append(ok)


def load(path):
	"""
	Read one emulator output file into {(shape, control): samples}, plus any complaints.

	The columns are described at the top of EmulateWaves.java.
	"""
	data, complaints = defaultdict(list), set()
	with open(path) as fh:
		for line in fh:
			p = line.split()
			if line.startswith("DATA"):
				tick, phase, stored = int(p[3]), int(p[4]), int(p[5])
				data[int(p[1]), int(p[2])].append((tick, phase, stored, p[6], *map(int, p[7:13])))
			elif line.startswith(("CHANGED", "ERROR")):
				complaints.add(line.strip())
	return data, complaints


def amount(control):
	"""
	A stored setting as -1 to 1.

	0 means "never set" and counts as the centre.
	"""
	return 0 if control in (0, 64) else (control - 64) / 63


def wrap(x):
	"""
	A number as the 32-bit signed value the chip would hold.

	The LFO loop shifts levels left by 4 and lets them wrap.
	"""
	return (x + (1 << 31)) % (1 << 32) - (1 << 31)


def stock_wave(shape, phase):
	"""
	The stock level of triangle, saw, reverse saw and square.

	What a normal setting must reproduce exactly.
	"""
	if shape == 0:
		return 2 * ((TOP - phase if phase >> 26 & 1 else phase) - (1 << 25))
	return (phase, TOP - phase, TOP if phase >> 26 & 1 else 0)[shape - 1]


def design(shape, phase, m):
	"""
	The shaped level for a control of m, -1 to 1.

	Negative leans towards a sine, positive drives into a clipper by up to 4 times.
	"""
	if shape == 3:
		return TOP if phase >= (1 - (0.5 + 0.48 * m)) * 2 * HALF else 0
	middle = 0 if shape == 0 else HALF
	x = (stock_wave(shape, phase) - middle) / HALF
	y = x + (math.sin(math.pi * x / 2) - x) * -m if m < 0 else max(-1, min(1, x * (1 + 3 * m)))
	return y * HALF + middle


def judge(name, data, complaints, exact):
	"""
	Check one run: four computed waves, then random.

	`exact` asks for bit-identical stock output at normal settings; when the setting is a sum of
	parameter and modulation, rounding may leave it a hair off centre.
	"""
	check("%s: no register damaged %s" % (name, sorted(complaints)[:3] or ""), not complaints)
	controls = sorted({c for s, c in data if s == 0})
	for shape, wave in enumerate(("triangle", "saw", "reverse saw", "square")):
		if exact:
			check("%s: %s at normal is identical to stock" % (name, wave),
				all(r[2] == stock_wave(shape, r[1]) for c in (0, 64) for r in data[shape, c]))
		rows = [(r, design(shape, r[1], amount(c))) for c in controls if amount(c) for r in data[shape, c]]
		worst = max(abs(r[2] - want) for r, want in rows) / TOP
		check("%s: %s follows the design, worst error %.1e" % (name, wave, worst), rows and worst < 2e-3)
		check("%s: %s cannot wrap around" % (name, wave), all(-(1 << 31) <= r[2] << 4 < 1 << 31 for r, _ in rows))
	worst = 0
	for control in controls:
		m = amount(control)
		if not m:
			continue
		for tick, phase, out, leave, r1, _, _, now, before, *_ in data[4, control]:
			f = min(1, phase / (2 * HALF) / abs(m))
			f = f * f * (3 - 2 * f) if m < 0 else f
			a, b = wrap(before << 4), wrap(now << 4)
			worst = max(worst, abs(out - (before + (now - before) * f)) / (1 << 29), abs(r1 - (a + (b - a) * f)) / (1 << 31))
	check("%s: random glides follow the design, worst error %.1e" % (name, worst), worst < 1e-4)


def main():
	"""
	Judge the plain and the modulated run, then random against stock.

	Random must keep producing the same sequence, whatever the setting.
	"""
	plain, a = load(sys.argv[1])
	split, b = load(sys.argv[2])
	stock, c = load(sys.argv[3])
	judge("parameter", plain, a, True)
	judge("parameter + modulation", split, b, False)
	pick = lambda rows, columns: [[r[i] for i in columns] for r in rows]
	check("random at normal is identical to stock",
		all(pick(plain[4, k], (2, 6, 7)) == pick(stock[4, k], (2, 6, 7)) for k in (0, 64)))
	check("every setting gives the same random sequence",
		all(pick(rows, (6, 7)) == pick(stock[4, 0], (6, 7)) for (shape, _), rows in plain.items() if shape == 4))
	check("random at top speed is identical to stock", plain[5, 127] and pick(plain[5, 127], range(2, 7)) == pick(stock[5, 127], range(2, 7)))
	return 0 if all(RESULTS) and not c else 1


if __name__ == "__main__":
	sys.exit(main())
