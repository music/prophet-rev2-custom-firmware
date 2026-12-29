#!/usr/bin/env python3
"""
check_listing.py -- compare Ghidra's disassembly of a built effect with its source.

A wrong opcode in sharc_asm.py would show up here as a different instruction. Also lists
every instruction form that the stock program never uses: the stock program is the only
proof available that this chip runs a form, so new ones deserve a look.

Usage: python3 -I check_listing.py <effect .lst> <output of EmulateHall.java or EmulateBbd.java> <stock listing.txt>
"""

import re
import sys


def plain(text):
	"""
	One spelling for both sides: no spaces, no unit name, numbers in hex, R for F in moves.

	Ghidra writes every moved register as R even when it holds a float.
	"""
	text = text.lstrip("_")
	text = re.sub(r"^(MOVE|S?COMP|MODIFY) (?=\S)", "", text) if not text.startswith("COMP(") else text
	text = re.sub(r"\bF(\d+) = (?=DM|0x)", r"R\1 = ", text)
	text = re.sub(r"(DM\([^)]*\) = )F", r"\1R", text)
	text = re.sub(r"-0x([0-9a-f]+)", lambda m: "0x%x" % (-int(m[1], 16) & 0xFFFFFFFF), text)
	text = re.sub(r"0x0*([0-9a-f]+)", r"0x\1", text)
	return text.replace(" ", "")


def form(text):
	"""
	An instruction with its register numbers and constants blanked out.

	Two instructions of one form differ only in operand fields.
	"""
	return re.sub(r"([RFIM])\d+", r"\1", re.sub(r"0x[0-9a-f]+", "#", plain(text)))


def main():
	"""
	Compare line by line, then report the forms new to this chip's program.

	Exit status 0 only if every instruction matches.
	"""
	with open(sys.argv[1]) as fh:
		want = [line.rstrip("\n").split(" ", 1) for line in fh]
	with open(sys.argv[2]) as fh:
		got = [line.rstrip("\n").split(" ", 2)[1:] for line in fh if line.startswith("CODE ")]
	with open(sys.argv[3]) as fh:
		known = {form(m[1]) for m in (re.match(r"sw:\w+\s+(.*)", line) for line in fh) if m}
	wrong = [(w, g) for w, g in zip(want, got) if w[0] != g[0] or plain(w[1]) != plain(g[1])]
	for w, g in wrong[:10]:
		print("DIFFERENT", w, g)
	ok = not wrong and len(want) == len(got)
	print("%-4s %d instructions written, %d disassembled, %d differ" % ("ok" if ok else "FAIL", len(want), len(got), len(wrong)))
	new = {}
	for _, text in got:
		if form(text) not in known:
			new.setdefault(form(text), []).append(text)
	for f, texts in sorted(new.items()):
		print("new form, used %d times: %s" % (len(texts), texts[0]))
	return 0 if ok else 1


if __name__ == "__main__":
	sys.exit(main())
