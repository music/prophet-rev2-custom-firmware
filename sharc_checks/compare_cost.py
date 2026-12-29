#!/usr/bin/env python3
"""
compare_cost.py -- processing time of the hall against the stock reverb, per 16-sample block.

Follows both programs through their loops and counts instructions, then adds stalls under
three assumptions, because the exact stall table of this chip could not be consulted:
  address  an address register written 1 or 2 instructions before use costs 2 or 1 cycles
  result   additionally, using an arithmetic result in the very next instruction costs 1
The second is only a what-if. The compiler that made the stock code spaces out address
registers but freely chains arithmetic (0x12848c: four dependent steps in a row), which it
would not do if chaining cost time. Two stock reverbs at once are a stock case, so being
cheaper on the first two lines means the hall should fit.

Usage: python3 -I compare_cost.py <output of EmulateHall.java> <stock listing.txt>
"""

import re
import sys


def trace(code, start):
	"""
	Yield the instructions executed from `start` to the function's return.

	Forward conditional jumps are not taken and nothing here loops with jumps, which is
	true of both reverbs (the stock one skips one instruction either way).
	"""
	order = sorted(code)
	at = {a: i for i, a in enumerate(order)}
	i, loops = at[start], []
	while True:
		a, text = order[i], code[order[i]]
		yield text
		if text.startswith("JUMP (M14"):
			yield from (code[order[i + 1]], code[order[i + 2]])
			return
		m = re.match(r"DO LCNTR = 0x(\w+),DO \(0x(\w+)\)", text)
		if m:
			loops.append([i + 1, int(m[2], 16), int(m[1], 16)])
		elif loops and a == loops[-1][1]:
			loops[-1][2] -= 1
			if loops[-1][2]:
				i = loops[-1][0]
				continue
			loops.pop()
		m = re.match(r"JUMP( IF \w+)? \(0x(\w+)\)", text)
		if m and not m[1] or m and "started" in m[0]:
			i = at[int(m[2], 16)]
			continue
		i += 1


def cost(texts):
	"""
	(instructions, plus address stalls, plus result stalls) of an instruction sequence.

	Post-modified pointers are not counted as written: the address unit handles those itself.
	"""
	count = address = result = 0
	recent = [set(), set()]
	previous = set()
	for text in texts:
		text = re.sub(r"^_?(MOVE|S?COMP|MODIFY|SHIFT) ", "", text)
		count += 1
		pointers = set(re.findall(r"[IM]\d+", " ".join(re.findall(r"(?:DM|MODIFY)\(([^)]*)\)", text))))
		if pointers & recent[0]:
			address += 2
		elif pointers & recent[1]:
			address += 1
		written = set(re.findall(r"\b([IM]\d+) = ", text))
		recent = [written, recent[0]]
		parts = re.split(r",\s*(?![^(]*\))", text)
		used = {r[1:] for p in parts for r in re.findall(r"[RF]\d+", p.split(" = ", 1)[-1])}
		result += bool(used & previous)
		previous = {p[1:].split(" = ")[0] for p in parts if re.match(r"[RF]\d+ = .*(\*|\+|-|TRUNC|FLOAT)", p) and "DM" not in p}
	return count, count + address, count + address + result


def main():
	"""
	Print the comparison; exit status 0 only if the hall is cheaper on the first two lines.

	The stock tone handler is left out, although the new build shortens it.
	"""
	with open(sys.argv[1]) as fh:
		hall = {int(m[1], 16): m[2] for m in (re.match(r"CODE (\w+) (.*)", x) for x in fh) if m}
	with open(sys.argv[2]) as fh:
		stock = {int(m[1], 16): m[2] for m in (re.match(r"sw:(\w+)\s+(.*)", x) for x in fh) if m}
	a, b = cost(trace(stock, 0x128264)), cost(trace(hall, 0x12C480))
	for name, x, y in zip(("instructions only", "with address stalls", "what if results stalled"), a, b):
		print("%-24s stock %5d   hall %5d   %.0f%%" % (name, x, y, 100 * y / x))
	return 0 if all(y < x for x, y in zip(a[:2], b[:2])) else 1


if __name__ == "__main__":
	sys.exit(main())
