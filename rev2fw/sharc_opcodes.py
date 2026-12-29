"""
sharc_opcodes.py -- the small assembler used by the LFO and Osc Slop code.

It spells instructions as opcodes, with the meaning in comments. It came first and still
builds those two features; write new code with sharc_asm.py, which takes readable text.
Two-operand encodings were learned from instructions in the stock program.
"""

import struct

ALWAYS, EQ, LT, GE, NE = 0x073E, 0x0700, 0x0702, 0x0722, 0x0720         # jump opcodes


def f32(value):
	"""
	A float as its 32-bit pattern.

	SHARC constants are raw bits, so floats must be spelled this way.
	"""
	return struct.unpack("<I", struct.pack("<f", value))[0]


class Asm:
	"""
	Collects 16-bit instruction words and resolves jumps to labels.

	F0 and R0 are the same register, seen as float or as integer.
	"""

	OPS = {"add": 0, "sub": 1, "pass": 2, "comp": 3, "fadd": 8, "fsub": 9,
	       "float": 10, "xor": 14, "fmul": 15}
	I4 = 0x14                   # register number of I4 as move instructions spell it

	def __init__(self, base):
		"""
		Start emitting at a program address.

		The address matters because jumps are encoded relative to themselves.
		"""
		self.base, self.words, self.labels, self.jumps = base, [], {}, []

	def op(self, *words):
		"""
		Append one instruction given as its 16-bit words.

		For every fixed encoding, with the mnemonic in the caller's comment.
		"""
		self.words += words

	def label(self, name):
		"""
		Name the current position.

		Jumps may refer to labels that come later.
		"""
		self.labels[name] = self.base + len(self.words)

	def jump(self, target, condition=ALWAYS):
		"""
		Jump to an address or label.

		Conditions refer to the last arithmetic result.
		"""
		self.jumps.append((len(self.words), target, condition))
		self.op(0, 0, 0)

	def finish(self):
		"""
		Resolve the jumps and return the words.

		Pads to an even count because the loader stores program memory in pairs.
		"""
		for at, target, opcode in self.jumps:
			rel = (self.labels.get(target, target) - (self.base + at)) & 0xFFFFFF
			self.words[at:at + 3] = [opcode, rel >> 16, rel & 0xFFFF]
		return self.words + [0x0001] * (len(self.words) % 2)

	def two(self, name, dst, src):
		"""
		dst = dst OP src (pass and float: dst = OP src; comp: flags only).

		Named operations keep the routines readable next to their comments.
		"""
		self.op(0xC000 | self.OPS[name] << 8 | dst << 4 | src)

	def imm(self, reg, value):
		"""
		Rn = 32-bit constant.

		For integers and raw bit patterns.
		"""
		self.op(0x0F00 | reg, value >> 16, value & 0xFFFF)

	def fimm(self, reg, value):
		"""
		Fn = float constant.

		Shorthand for the commonest kind of constant here.
		"""
		self.imm(reg, f32(value))

	def trunc(self, dst, src):
		"""
		Rdst = TRUNC Fsrc.

		Float to integer.
		"""
		self.op(0x018C, 0xD000 | dst << 8 | src << 4)

	def clip(self, reg, limit):
		"""
		Freg = CLIP Freg BY Flimit.

		Limits to plus or minus the magnitude in Flimit.
		"""
		self.op(0x018E, 0x3000 | reg << 8 | reg << 4 | limit)

	def shl4(self, dst, src):
		"""
		Rdst = Rsrc << 4, wrapping.

		The same scaling the stock loop applies to every LFO level.
		"""
		self.op(0x023E, 0x0000, 0x0400 | dst << 4 | src)

	def index(self, address):
		"""
		I4 = a fixed data address.

		Always followed by an indexed read or write.
		"""
		self.op(0x0F14, address >> 16, address & 0xFFFF)

	def offset(self, reg):
		"""
		M4 = Rreg.

		M4 is the variable part of every table lookup here.
		"""
		self.op(0x703E | reg >> 2 << 6 | reg >> 1 & 1, (reg & 1) << 15 | 0x123F)

	def lookup(self, target):
		"""
		target = DM(M4,I4), where target is a data register number or I4 itself.

		The basic table read.
		"""
		self.op(0x493E, target << 7 | 0x3F)

	def load(self, reg, field):
		"""
		Rreg = DM(field,I4).

		Reads one destination of the voice I4 points at.
		"""
		self.op(0xA800 | reg, 0, field)

	def store(self, field, reg):
		"""
		DM(field,I4) = Rreg.

		Writes one destination of the voice I4 points at.
		"""
		self.op(0xA900 | reg, 0, field)


def jump_words(at, target):
	"""
	The three words of an unconditional jump placed at `at`.

	The usual way to divert stock code: replace one 3-word instruction with it.
	"""
	c = Asm(at)
	c.jump(target)
	return tuple(c.finish()[:3])
