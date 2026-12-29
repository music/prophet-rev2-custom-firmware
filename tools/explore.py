#!/usr/bin/env python3
"""
explore.py -- answer the everyday questions about the PIC32 firmware.

Usage: python3 tools/explore.py <file.syx> <command> [arguments]     (official or modified)

  disasm ADDRESS [COUNT]   disassemble; shows the strings and addresses that are loaded
                           (needs `pip install capstone`)
  function ADDRESS         where does the function around this address start?
  callers ADDRESS          which instructions call this function directly?
  jumps ADDRESS            which branches, jumps and jump tables lead here?
  refs ADDRESS             who uses this address, as a stored word or in code?
  gp OFFSET                who reads and writes this $gp-relative variable (e.g. -0x7e20)?
  tables LOW HIGH          jump tables whose entries all point into this range
  names TABLE              a list of names; TABLE is one of the presets below, or ADDRESS,COUNT
  ccs                      which code handles each MIDI CC

Name tables: params, destinations, sources, effects, tunings, divisions.
Indirect calls (jalr) are not found by `callers`. Data disassembles into nonsense.
"""

import os
import struct
import sys

sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")]
from rev2fw import syx
from rev2fw.layout import FLASH

TABLES = {"params": (0x9D0CE4B4, 378), "destinations": (0x9D0CD428, 54), "sources": (0x9D0CD5C0, 23),
	"effects": (0x9D0CDAA8, 14), "tunings": (0x9D0CD6F0, 22), "divisions": (0x9D0CD908, 13)}
CC_TABLE, CC_OTHER = 0x9D0B0888, 0x9D0B0E58
BRANCHES = {1: "bltz/bgez", 4: "beq", 5: "bne", 6: "blez", 7: "bgtz", 20: "beql", 21: "bnel", 22: "blezl", 23: "bgtzl"}
LOADS = {32: "lb", 33: "lh", 35: "lw", 36: "lbu", 37: "lhu"}
STORES = {40: "sb", 41: "sh", 43: "sw"}


def signed(value):
	"""
	A 16-bit field as a signed number.

	MIPS branch distances and offsets are signed.
	"""
	return value - (value >> 15 << 16)


class Firmware:
	"""
	One decoded image with a method per command.

	The image is one flat piece: address = 0x9d000000 + offset.
	"""

	def __init__(self, path):
		"""
		Decode the file and keep it both as bytes and as 32-bit words.

		Most searches go word by word.
		"""
		with open(path, "rb") as fh:
			self.image = syx.decode(fh.read())
		self.words = struct.unpack("<%dI" % (len(self.image) // 4), self.image)

	def code(self):
		"""
		Every aligned word as (address, word).

		Includes data, so expect a few false hits.
		"""
		return ((FLASH + 4 * i, w) for i, w in enumerate(self.words))

	def word(self, address):
		"""
		The 32-bit word at an address.

		For following tables.
		"""
		return self.words[(address - FLASH) // 4]

	def text(self, address):
		"""
		The printable string at an address, or None.

		Used to label pointers.
		"""
		at = address - FLASH
		if not 0 <= at < len(self.image):
			return None
		raw = self.image[at:at + 64].split(b"\0")[0]
		return raw.decode("ascii") if raw and all(32 <= c < 127 for c in raw) else None

	def disasm(self, address, count="48"):
		"""
		Print a disassembly with resolved addresses.

		A lui is remembered until the next one for the same register, which is a guess across
		branches but nearly always right.
		"""
		import capstone
		md = capstone.Cs(capstone.CS_ARCH_MIPS, capstone.CS_MODE_MIPS32 | capstone.CS_MODE_LITTLE_ENDIAN)
		start, high = int(address, 0), {}
		for at in range(start, start + 4 * int(count, 0), 4):
			w = self.word(at)
			op, rs, rt, low = w >> 26, w >> 21 & 31, w >> 16 & 31, w & 0xFFFF
			note = ""
			if op == 15:
				high[rt] = low << 16
			elif rs in high and (op in (9, 13) or op in LOADS or op in STORES):
				target = high[rs] + (low if op == 13 else signed(low)) & 0xFFFFFFFF
				text = self.text(target)
				note = "   ; 0x%08x%s" % (target, ' "%s"' % text if text else "")
			found = list(md.disasm(struct.pack("<I", w), at))
			body = "%-8s %s" % (found[0].mnemonic, found[0].op_str) if found else ".word    0x%08x" % w
			print("0x%08x  %08x  %s%s" % (at, w, body, note))

	def function(self, address):
		"""
		Walk back to the nearest instruction that reserves stack space.

		Small functions without a stack frame are missed.
		"""
		for at in range(int(address, 0) & ~3, FLASH, -4):
			w = self.word(at)
			if w >> 16 == 0x27BD and w & 0x8000:
				print("function starts at 0x%08x, frame %d bytes" % (at, -signed(w & 0xFFFF)))
				return
		print("not found")

	def callers(self, address):
		"""
		Print every direct call.

		jal holds the full target, so none are missed.
		"""
		want = 3 << 26 | int(address, 0) >> 2 & 0x3FFFFFF
		for at, w in self.code():
			if w == want:
				print("0x%08x" % at)

	def jumps(self, address):
		"""
		Print everything that leads to an address other than by falling into it.

		Useful before patching: code you overwrite must not be a jump target.
		"""
		target = int(address, 0)
		for at, w in self.code():
			op = w >> 26
			if op in BRANCHES and at + 4 + 4 * signed(w & 0xFFFF) == target:
				print("0x%08x  %s" % (at, BRANCHES[op]))
			elif op in (2, 3) and (w & 0x3FFFFFF) << 2 | 0x90000000 == target:
				print("0x%08x  %s" % (at, "j" if op == 2 else "jal"))
			elif w == target:
				print("0x%08x  stored word (jump table?)" % at)

	def refs(self, address):
		"""
		Print uses of an address: stored words, and lui followed by a low half.

		The second half may come up to 8 instructions later.
		"""
		target = int(address, 0)
		high, low = target + 0x8000 >> 16, target & 0xFFFF
		for at, w in self.code():
			if w == target:
				print("0x%08x  stored word" % at)
			if w >> 26 != 15 or w & 0xFFFF not in (high, target >> 16):
				continue
			reg = w >> 16 & 31
			for x_at in range(at + 4, min(at + 36, FLASH + len(self.image)), 4):
				x = self.word(x_at)
				op = x >> 26
				right_half = high if op != 13 else target >> 16
				if x >> 21 & 31 == reg and x & 0xFFFF == low and w & 0xFFFF == right_half and (op in (9, 13) or op in LOADS or op in STORES):
					print("0x%08x  lui, completed at 0x%08x (%s)" % (at, x_at, {9: "addiu", 13: "ori", **LOADS, **STORES}[op]))
					break

	def gp(self, offset):
		"""
		Print the instructions that touch one global variable.

		Globals are reached through $gp, which is 0x80010000 in this firmware.
		"""
		want = int(offset, 0) & 0xFFFF
		for at, w in self.code():
			op = w >> 26
			if w >> 21 & 31 == 28 and w & 0xFFFF == want and (op in LOADS or op in STORES):
				print("0x%08x  %-5s %s" % (at, "WRITE" if op in STORES else "read", {**LOADS, **STORES}[op]))

	def tables(self, low, high):
		"""
		Print runs of 6 or more pointers into a range.

		The entry number is usually the event, button or parameter being handled.
		"""
		low, high, run = int(low, 0), int(high, 0), []
		for at, w in [*self.code(), (0, 0)]:
			if low <= w < high:
				run.append((at, w))
				continue
			if len(run) >= 6:
				print("table at 0x%08x, %d entries" % (run[0][0], len(run)))
				for i, (_, target) in enumerate(run):
					print("  %3d  0x%08x" % (i, target))
			run = []

	def names(self, table):
		"""
		Print a table of pointers to strings.

		These lists turn the numbers in the code into meaning.
		"""
		start, count = TABLES[table] if table in TABLES else (int(x, 0) for x in table.split(","))
		for i in range(count):
			print("%3d  %s" % (i, self.text(self.word(start + 4 * i)) or ""))

	def ccs(self):
		"""
		Print the handler of each MIDI CC.

		CCs without one are looked up in a second table that maps them to parameters.
		"""
		for cc in range(128):
			target = self.word(CC_TABLE + 4 * cc)
			ident = struct.unpack_from("<H", self.image, 0x9D0DFCF0 - FLASH + 2 * cc)[0]
			if target != CC_OTHER:
				print("%3d  0x%08x" % (cc, target))
			else:
				print("%3d  %s" % (cc, "unused" if ident == 0xFF else "parameter %d" % ident))


def main():
	"""
	Run the method named by the command.

	The method list doubles as the list of valid commands.
	"""
	commands = ("disasm", "function", "callers", "jumps", "refs", "gp", "tables", "names", "ccs")
	if len(sys.argv) < 3 or sys.argv[2] not in commands:
		sys.exit(__doc__)
	getattr(Firmware(sys.argv[1]), sys.argv[2])(*sys.argv[3:])


if __name__ == "__main__":
	main()
