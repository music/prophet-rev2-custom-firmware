"""
mips.py -- small tools for patching the main processor's code (PIC32, MIPS32, little-endian).

Not a full assembler: instructions are built from their fields. Branch and jump delay slots
are written out explicitly, exactly as they run.
"""

import struct

from .layout import FLASH, FLASH_END, NEW_DATA

ZERO, V0, V1, A0, A1, A2, A3 = 0, 2, 3, 4, 5, 6, 7
T0, T1, T2, S0, S1, S2, S3, S4, SP, RA = 8, 9, 10, 16, 17, 18, 19, 20, 29, 31

BEQ, BNE, ADDIU, SLTI, SLTIU, XORI, LUI = 4, 5, 9, 10, 11, 14, 15       # for i_type
LW, LBU, LHU, SH, SW = 35, 36, 37, 41, 43
SLL, JR, MOVN, ADDU, SLT, SLTU = 0, 8, 11, 33, 42, 43                   # for r_type


def r_type(funct, rd, rs, rt, shift=0):
	"""
	A register instruction word: rd = rs <funct> rt.

	Shifts take their source in rt and leave rs at 0.
	"""
	return rs << 21 | rt << 16 | rd << 11 | shift << 6 | funct


def i_type(op, rt, rs, imm):
	"""
	An instruction word with a 16-bit constant: arithmetic, loads, stores and branches.

	Negative constants are fine.
	"""
	return op << 26 | rs << 21 | rt << 16 | imm & 0xFFFF


def jump(target, link=False):
	"""
	A j or jal word.

	All firmware code lies in one 256 MB region, as these instructions require.
	"""
	return (3 if link else 2) << 26 | target >> 2 & 0x3FFFFFF


def hi_lo(value):
	"""
	Split a value for a lui/addiu pair.

	addiu sign-extends, so the upper half must absorb the borrow.
	"""
	return (value + 0x8000) >> 16 & 0xFFFF, value & 0xFFFF


def load_address(reg, address):
	"""
	The two words that load a 32-bit constant.

	The usual way MIPS code refers to a fixed address.
	"""
	hi, lo = hi_lo(address)
	return [i_type(LUI, reg, 0, hi), i_type(ADDIU, reg, reg, lo)]


class Code:
	"""
	A list of instruction words with named branch targets.

	Exists because counting branch distances by hand is the easiest way to break a build.
	"""

	def __init__(self):
		"""
		Start empty.

		Branches are resolved in finish().
		"""
		self.words, self.labels, self.branches = [], {}, []

	def op(self, *words):
		"""
		Append finished instruction words.

		The slot after every branch or jump is written out explicitly by the caller.
		"""
		self.words += words

	def label(self, name):
		"""
		Name the next instruction.

		Names must be unique.
		"""
		assert name not in self.labels
		self.labels[name] = len(self.words)

	def branch(self, op, rs, rt, name):
		"""
		Append beq or bne to a label.

		The distance is filled in later.
		"""
		self.branches.append((len(self.words), name))
		self.words.append(i_type(op, rt, rs, 0))

	def call(self, target, slot=0):
		"""
		Append a call and its delay slot.

		The slot usually loads the last argument.
		"""
		self.op(jump(target, link=True), slot)

	def finish(self):
		"""
		Resolve the branches; returns the words.

		Distances count from the delay slot.
		"""
		for at, name in self.branches:
			self.words[at] |= self.labels[name] - at - 1 & 0xFFFF
		return self.words


class Image:
	"""
	The 1 MB flash image being edited.

	Every edit states what it expects to find, so a wrong address stops the build instead of
	producing broken firmware. New code and tables go to erased flash through the add methods.
	"""

	def __init__(self, image):
		"""
		Work on a copy and start allocating at NEW_DATA.

		The area must be erased (0xff). Zeros do not count: they can be data.
		"""
		self.bytes = bytearray(image)
		self.free = NEW_DATA
		assert set(self.bytes[NEW_DATA - FLASH:]) == {0xFF}, "the SHARC program has grown into NEW_DATA"

	def read(self, fmt, address):
		"""
		Unpack values from the image, with a struct format.

		Used to extend stock tables rather than retyping them.
		"""
		return struct.unpack_from(fmt, self.bytes, address - FLASH)

	def replace(self, address, old, new):
		"""
		Replace consecutive 32-bit words.

		`old` is what stock holds there; anything else is an error.
		"""
		found = self.read("<%dI" % len(old), address)
		assert found == tuple(old), "0x%08x holds %s, expected %s" % (address, [hex(x) for x in found], [hex(x) for x in old])
		struct.pack_into("<%dI" % len(new), self.bytes, address - FLASH, *new)

	def add(self, data, align=4):
		"""
		Store data in erased flash; returns its address.

		Always at least word aligned, so it can hold code as well as tables.
		"""
		address = self.free
		at = address - FLASH
		assert address + len(data) <= FLASH_END, "out of flash"
		assert set(self.bytes[at:at + len(data)]) <= {0xFF}
		self.bytes[at:at + len(data)] = data
		self.free = address + len(data) + align - 1 & -align
		return address

	def add_words(self, words, align=4):
		"""
		Store 32-bit words; returns their address.

		For code and pointer tables.
		"""
		return self.add(struct.pack("<%dI" % len(words), *words), align)

	def add_text(self, text):
		"""
		Store a zero-terminated string; returns its address.

		For the names shown on the screen.
		"""
		return self.add(text.encode("ascii") + b"\0")

	def start_section(self):
		"""
		Leave a gap of at least 64 bytes and align to 16.

		Keeps separate features apart, and easy to spot in a hex editor.
		"""
		used = len(bytes(self.bytes[NEW_DATA - FLASH:]).rstrip(b"\xff"))
		self.free = NEW_DATA + (used + 64 + 15 & ~15)
