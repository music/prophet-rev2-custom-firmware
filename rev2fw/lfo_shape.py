"""
lfo_shape.py -- LFO Shape Mod: a continuous shape control for all four LFOs.

What the player gets:
  * LFO 1-4 Shape Mod, four entries at the end of Misc Params, -63 to +63, saved per layer
  * LFO1 Shape to LFO4 Shape at the end of the modulation destination lists, per voice
    negative: triangle and saws round, square narrows, random glides on a curve
    positive: triangle and saws clip, square widens, random glides in straight lines

Two processors change together. The PIC32 (menus, knobs, program storage) gets new table
entries and one small routine; the SHARC (LFOs, modulation matrix) gets new wave code and
larger destination arrays.

Stored value: 0 = never set = normal, 1-127 = -63 to +63 with 64 = normal. The four program
bytes used, 204-207, are 0 in stock programs, so old programs sound as before.
"""

import math
import struct

from .layout import LFO_CODE, LFO_RAM
from .mips import (A0, A1, A2, ADDIU, ADDU, BEQ, BNE, JR, LBU, MOVN, RA, S0, SLL, SLT, SLTI, SLTIU, T0, T1, V0, XORI, ZERO,
	i_type, jump, load_address, r_type)
from .sharc_opcodes import EQ, GE, LT, NE, Asm

# ---------------------------------------------------------------------------- SHARC: waves
# Every routine uses only R0, R1, R2, R4, R8 and R12, which the LFO loop reloads after the
# shape routine returns. R15 (the random seed) changes exactly as in stock.

SHAPE_TABLE = 0xB341E           # five entries: triangle, saw, reverse saw, square, random
SHAPE_ROUTINES = (0x127A53, 0x128215, 0x12821A, 0x128221, 0x12822C)     # the stock ones
RETURN_TO = 0x127A5F            # where every stock shape routine rejoins the LFO loop
RETURN_AFTER_LEVEL = 0x127A6B   # the same, once R1 holds the level already scaled
STOCK_NOISE = 0x128237          # stock branch: a new random value every tick (LFO at top speed)
HALF = 1 << 26                  # the triangle's peak, and the midpoint of the saws
RANDOM_NOW = 0xB3396            # stock array: each LFO's current random level
RANDOM_PREV = LFO_RAM           # new array: the level before it, 64 words
PREV_OFFSET = RANDOM_PREV - RANDOM_NOW
PARAM_OFFSET = 204 - 70         # I5 points at program parameter 70 + LFO; Shape Mod is 204 + LFO
DEST_OFFSET = 54 - 20           # I2 points at destination 20 + LFO; Shape Mod is 54 + LFO

# sin(pi/2 * x) as x*(A + B*x^2 + C*x^4), fitted to reach exactly 1 with zero slope at x = 1
SIN_A = math.pi / 2
SIN_C = SIN_A - 1.5
SIN_B = 1 - SIN_A - SIN_C

# Destination arrays: 16 voices x 54 floats, twice. Moved because they cannot grow in place.
OLD_ARRAYS = (0xB3D92, 0xB40F2)
NEW_ARRAYS = (RANDOM_PREV + 64, RANDOM_PREV + 64 + 16 * 58)


def emit_control(c):
	"""
	F0 = Shape Mod parameter + modulation, or leave at once when they cancel out.

	Leaving early is what makes a normal setting identical to stock rather than merely close.
	Modulation of 1.0 moves the control by 126 steps, end to end, matching how the other
	parameters respond to a full-scale source at full amount.
	"""
	unset = "unset %d" % len(c.words)       # a unique label for each expansion
	c.op(0xAA00, 0, PARAM_OFFSET)           # R0 = DM(134,I5)
	c.two("pass", 0, 0)
	c.jump(unset, EQ)                       # 0 = never set = same as centre
	c.imm(4, 64)
	c.two("sub", 0, 4)
	c.label(unset)
	c.two("float", 0, 0)
	c.fimm(4, 1 / 63)
	c.two("fmul", 0, 4)
	c.op(0xA404, 0, DEST_OFFSET)            # R4 = DM(34,I2)          this voice's modulation
	c.two("fadd", 4, 4)
	c.two("fadd", 0, 4)
	c.fimm(4, 1.0)
	c.clip(0, 4)
	c.two("pass", 0, 0)
	c.jump(RETURN_TO, EQ)


def emit_bend(c):
	"""
	Round or clip the wave whose centred sample is in R2, then add R12 and return.

	Shared by triangle and both saws, so the three always match.
	"""
	c.label("bend")
	c.two("float", 2, 2)
	c.fimm(4, 1 / HALF)
	c.two("fmul", 2, 4)                     # F2 = x, -1..1
	c.two("pass", 0, 0)                     # the sign bit of a float reads as an integer sign
	c.jump("clip", GE)
	c.two("pass", 4, 2)
	c.two("fmul", 4, 4)                     # F4 = x^2
	c.fimm(8, SIN_C)
	c.two("fmul", 8, 4)
	c.fimm(1, SIN_B)
	c.two("fadd", 8, 1)
	c.two("fmul", 8, 4)
	c.fimm(1, SIN_A)
	c.two("fadd", 8, 1)
	c.two("fmul", 8, 2)                     # F8 = sin(pi/2 x)
	c.two("fsub", 8, 2)
	c.two("fmul", 8, 0)                     # control is negative here
	c.two("fsub", 2, 8)                     # x + |control| * (sin - x)
	c.jump("scale")
	c.label("clip")
	c.fimm(4, 3.0)
	c.two("fmul", 4, 0)
	c.fimm(8, 1.0)
	c.two("fadd", 4, 8)
	c.two("fmul", 2, 4)                     # x * (1 + 3 * control)
	c.label("scale")
	# Just under 1: the loop shifts saws left 4 bits, so reaching 2^27 would wrap.
	c.imm(0, 0x3F7FFFFE)
	c.clip(2, 0)
	c.fimm(4, HALF)
	c.two("fmul", 2, 4)
	c.trunc(2, 2)
	c.two("add", 2, 12)
	c.op(0x9772)                            # DM(I3,M5) = R2
	c.jump(RETURN_TO)


def emit_square(c):
	"""
	Square: low, then high, with the switch point moved by the control.

	Stock is low for the first half of the cycle; the reset edge never moves.
	"""
	c.label("square")
	c.op(0x9352)                            # R2 = DM(I1,M5)
	c.op(0x023E, 0x0033, 0x1A02)            # BTST R2 BY 26
	c.op(0x4770, 0x8FBF)                    # IF NOT SZ DM(M5,I3) = I15   full scale
	c.op(0x4750, 0x96BF)                    # IF SZ DM(M5,I3) = M13       zero
	emit_control(c)
	c.fimm(4, 0.48 * 2 * HALF)
	c.two("fmul", 4, 0)
	c.trunc(4, 4)
	c.imm(2, HALF)
	c.two("sub", 2, 4)                      # R2 = switch point
	c.op(0x9351)                            # R1 = DM(I1,M5)
	c.two("comp", 1, 2)
	c.jump("low", LT)
	c.two("pass", 2, 14)                    # R2 = full scale
	c.op(0x9772)
	c.jump(RETURN_TO)
	c.label("low")
	c.two("xor", 2, 2)
	c.op(0x9772)
	c.jump(RETURN_TO)


def emit_random(c, stock):
	"""
	Random: glide from the previous level to the current one.

	The stock level is about four times larger than the other waves. The loop then
	wraps it (<< 4) for the LFO's own destination, while the mod matrix reads it
	unwrapped, so each path gets its own interpolation. Interpolating once would
	make one of them jump wherever the wrap falls between two levels.
	"""
	c.label("random")
	c.op(0x9A08, 0x016F)                    # R2 = DM(-0x11,I5)       LFO frequency
	c.op(0x0180, 0xB025)                    # COMPU(R2, R5)           150 = top speed
	c.jump("stepped", LT)
	c.two("pass", 2, 0)                     # R0 = clock sync on?
	c.jump("stepped", NE)
	c.jump(STOCK_NOISE)                     # top speed: noise, left exactly as stock
	c.label("stepped")
	c.op(0x9352)                            # R2 = DM(I1,M5)
	c.two("pass", 2, 2)
	c.jump("have level", NE)
	c.op(0x9952)                            # R2 = DM(I4,M5)
	c.op(0xA902, PREV_OFFSET >> 16, PREV_OFFSET & 0xFFFF)   # DM(PREV,I4) = R2
	c.op(*stock(0x12824F, 16))              # the stock code for the next random number
	c.label("have level")
	c.op(0x9952)                            # R2 = DM(I4,M5)
	c.op(0x9772)                            # DM(I3,M5) = R2          stock result
	emit_control(c)
	c.op(0x9351)                            # R1 = DM(I1,M5)
	c.two("float", 1, 1)
	c.fimm(4, 1 / (2 * HALF))
	c.two("fmul", 1, 4)                     # F1 = position in the step, 0..1
	c.two("pass", 8, 0)
	c.jump("magnitude", GE)
	c.two("xor", 8, 8)
	c.two("fsub", 8, 0)
	c.label("magnitude")                    # F8 = |control| = share of the step spent gliding
	c.fimm(4, 2.0 ** -20)                   # modulation can be vanishingly small: keep 1/F8 finite
	c.two("fadd", 8, 4)
	c.op(0x018C, 0x4480)                    # F4 = RECIPS F8          rough 1/F8
	for _ in range(2):                      # two Newton steps make it exact enough
		c.fimm(2, 2.0)
		c.two("pass", 12, 8)
		c.two("fmul", 12, 4)
		c.two("fsub", 2, 12)
		c.two("fmul", 4, 2)
	c.two("fmul", 1, 4)
	c.fimm(2, 1.0)
	c.op(0x018E, 0x1112)                    # F1 = MIN(F1, F2)        then hold
	c.two("pass", 0, 0)
	c.jump("straight", GE)
	c.fimm(8, 3.0)
	c.fimm(4, 2.0)
	c.two("fmul", 4, 1)
	c.two("fsub", 8, 4)
	c.two("fmul", 1, 1)
	c.two("fmul", 1, 8)                     # F1 = F1^2 * (3 - 2 F1)
	c.label("straight")
	c.op(0x9952)                            # R2 = DM(I4,M5)          this level
	c.op(0xA804, PREV_OFFSET >> 16, PREV_OFFSET & 0xFFFF)   # R4 = DM(PREV,I4)
	c.shl4(8, 2)
	c.shl4(12, 4)
	c.two("float", 8, 8)
	c.two("float", 12, 12)
	c.two("fsub", 8, 12)
	c.two("fmul", 8, 1)
	c.two("fadd", 12, 8)                    # F12 = wrapped path, already << 4
	c.imm(0, 0x4EFFFFFF)
	c.clip(12, 0)
	c.two("float", 2, 2)
	c.two("float", 4, 4)
	c.two("fsub", 2, 4)
	c.two("fmul", 2, 1)
	c.two("fadd", 2, 4)
	c.trunc(2, 2)
	c.op(0x9772)                            # DM(I3,M5) = R2          mod matrix path
	c.trunc(4, 12)
	# What the loop does next in stock, then R1 = our level instead of DM << 4
	c.op(*stock(0x127A5F, 9))
	c.two("pass", 1, 4)
	c.jump(RETURN_AFTER_LEVEL)


def make_waves(stock):
	"""
	Assemble all five routines; returns (words, their five addresses).

	`stock(address, count)` reads stock instructions, so the parts that must behave exactly as
	before are taken from the user's own firmware file.
	"""
	assert stock(0x127A68, 3) == (0x023E, 0x0000, 0x0411)      # R1 = R1 << 4, which emit_random replaces
	c = Asm(LFO_CODE)
	c.label("triangle")
	c.op(*stock(0x127A53, 11))              # R2 = the stock triangle
	c.op(0x9772)                            # DM(I3,M5) = R2          the result if shape is normal
	emit_control(c)
	c.two("xor", 12, 12)                    # already centred on zero
	c.jump("bend")
	c.label("reverse")
	c.op(0x9352, 0x0180, 0x22E2)            # R2 = R14 - DM(I1,M5)
	c.jump("saws")
	c.label("saw")
	c.op(0x9352)                            # R2 = DM(I1,M5)
	c.label("saws")
	c.op(0x9772)
	emit_control(c)
	c.imm(12, HALF)
	c.two("sub", 2, 12)
	emit_bend(c)
	emit_square(c)
	emit_random(c, stock)
	return c.finish(), [c.labels[n] for n in ("triangle", "saw", "reverse", "square", "random")]


def widen_arrays(program):
	"""
	Make room for 58 destinations per voice instead of 54.

	Every reader goes through pointer tables built from these constants, so nothing else in the
	program refers to the old layout.
	"""
	edits = {
		0x126D03: ((0x0F1C, 0x000B, OLD_ARRAYS[1] & 0xFFFF), (0x0F1C, 0x000B, NEW_ARRAYS[1] & 0xFFFF)),
		0x126D1B: ((0x0F1D, 0x000B, OLD_ARRAYS[0] & 0xFFFF), (0x0F1D, 0x000B, NEW_ARRAYS[0] & 0xFFFF)),
		0x127537: ((0x0F1D, 0x000B, OLD_ARRAYS[0] & 0xFFFF), (0x0F1D, 0x000B, NEW_ARRAYS[0] & 0xFFFF)),
		0x126D2D: ((0x1645, 0, 54), (0x1645, 0, 58)),
		0x126D30: ((0x1644, 0, 54), (0x1644, 0, 58)),
		0x127549: ((0x1644, 0, 54), (0x1644, 0, 58)),
		0x12754C: ((0x1645, 0, 54), (0x1645, 0, 58)),
		0x126D7F: ((0x0C00, 54 << 8, 3), (0x0C00, 58 << 8, 3)),     # clear loop count
	}
	for address, (old, new) in edits.items():
		program.replace_code(address, old, new)


def apply_sharc(program):
	"""
	Add the waves to a SharcProgram and widen its destination arrays.

	Call reserve_ram() as well.
	"""
	words, addresses = make_waves(program.code)
	program.replace_data(SHAPE_TABLE, SHAPE_ROUTINES, addresses)
	program.add_code(LFO_CODE, words)
	widen_arrays(program)


def reserve_ram(program):
	"""
	Have our variables cleared at power-on.

	Separate from apply_sharc() only to keep the block order of the tested build.
	"""
	program.add_zeros(RANDOM_PREV, 64 + 2 * 16 * 58)


# ---------------------------------------------------------------------- PIC32: parameters

SLOTS = range(204, 208)         # unused program bytes, now LFO 1-4 Shape Mod
MISC_LIST = 0x9D0CE974          # parameter ids on the Misc Params page
MISC_STOCK = 16                 # entries before the "load layer" screen at position 16
NAMES = 0x9D0CE4B4              # parameter name pointers
LIMITS = 0x9D0D69A4             # u16 maximum, u16 default for each parameter
DISPLAY = 0x9D0BF2A4            # jump table: how to write each parameter's value
DEST_NAMES = 0x9D0CD428         # 54 destination name pointers
CLAMP_ADD = 0x9D0E77A4          # stock clamp(value + change, 0..max)
SEQ_SLEW = 53                   # a destination only sequencer tracks 2 and 4 have
# Destination parameters: Env 3, LFOs, mod matrix, fixed mod sources, sequencer tracks
DESTS = (30, *range(65, 69), *range(93, 101), *range(102, 111, 2), *range(111, 115))
WITH_SLEW = (112, 114)
KIND_SHAPE, KIND_DEST = 1, 2


def change_routine(kinds):
	"""
	Replacement for the stock "add the knob movement" step, for every parameter.

	In: A0 value, A1 change, A2 maximum, S0 parameter id. Out: V0 new value.
	Shape Mod: a value never set (0) counts as centre (64), and 0 is never written.
	Destinations: steps over Seq Slew where it does not exist. Anything else goes to
	the stock routine untouched.
	"""
	return [
		i_type(SLTIU, T0, S0, 256),             # sltiu t0, s0, 256
		i_type(BEQ, ZERO, T0, 25),              # beqz  t0, stock
		*load_address(T0, kinds),               # (first word is the delay slot, harmless)
		r_type(ADDU, T0, T0, S0),               # addu  t0, t0, s0
		i_type(LBU, T0, T0, 0),                 # lbu   t0, 0(t0)
		i_type(BEQ, ZERO, T0, 20),              # beqz  t0, stock
		i_type(ADDIU, T1, ZERO, KIND_DEST),     # li    t1, 2
		i_type(BEQ, T1, T0, 9),                 # beq   t0, t1, dest
		0,
		# Shape Mod
		i_type(BNE, ZERO, A0, 2),               # bnez  a0, 1f
		0,
		i_type(ADDIU, A0, ZERO, 64),            # li    a0, 64
		r_type(ADDU, V0, A0, A1),               # 1: addu v0, a0, a1
		i_type(SLTI, T0, V0, 1),                # slti  t0, v0, 1
		i_type(ADDIU, T1, ZERO, 1),             # li    t1, 1
		i_type(BEQ, ZERO, ZERO, 6),             # b     top
		r_type(MOVN, V0, T1, T0),               # movn  v0, t1, t0
		# dest: below 0 becomes 0, Seq Slew becomes its neighbour in the direction of travel
		r_type(ADDU, V0, A0, A1),               # dest: addu v0, a0, a1
		r_type(SLT, T0, V0, ZERO),              # slt   t0, v0, zero
		r_type(MOVN, V0, ZERO, T0),             # movn  v0, zero, t0
		i_type(ADDIU, T1, ZERO, SEQ_SLEW),      # li    t1, 53
		i_type(BEQ, T1, V0, 5),                 # beq   v0, t1, slew
		r_type(SLT, T0, A2, V0),                # top: slt t0, a2, v0  (also the delay slot)
		r_type(JR, 0, RA, 0),                   # jr    ra
		r_type(MOVN, V0, A2, T0),               # movn  v0, a2, t0
		0,
		jump(CLAMP_ADD),                        # stock: j clamp_add
		# slew: t0 = (change > 0) ? 2 : 0, result 52 + t0
		r_type(SLT, T0, ZERO, A1),              # slew: slt t0, zero, a1
		r_type(SLL, T0, 0, T0, 1),              # sll   t0, t0, 1
		r_type(JR, 0, RA, 0),                   # jr    ra
		i_type(ADDIU, V0, T0, SEQ_SLEW - 1),    # addiu v0, t0, 52
	]


def add_parameters(p):
	"""
	Make slots 204-207 visible, editable and displayed as -63..+63.

	The slots are already saved with programs, sent in dumps and pushed to the SHARC,
	so no storage or transfer code changes.
	"""
	for n, slot in enumerate(SLOTS):
		blank = p.read("<I", NAMES + 4 * slot)[0]
		assert p.read("B", blank)[0] == 0
		p.replace(NAMES + 4 * slot, [blank], [p.add_text("LFO %d  Shape Mod" % (n + 1))])
		p.replace(LIMITS + 4 * slot, [15], [127])
	# value 0 -> "0", else value - 64; then the stock number-drawing code
	draw = p.add_words([
		i_type(BEQ, ZERO, A1, 2),               # beqz  a1, 1f
		i_type(ADDIU, A0, ZERO, 0),             # li    a0, 0
		i_type(ADDIU, A0, A1, -64),             # addiu a0, a1, -64
		jump(0x9D0BF1B4, link=True),            # 1: jal number to text
		0,
		jump(0x9D0BF768),                       # j     append and return
		0,
	])
	p.replace(DISPLAY + 4 * SLOTS[0], [0x9D0BFCB0] * 4, [draw] * 4)
	# The page: 16 stock entries, the stock screen at position 16, then the new four.
	stock = p.read("<%dH" % (MISC_STOCK + 1), MISC_LIST)
	table = p.add(struct.pack("<%dH" % (MISC_STOCK + 5), *stock, *SLOTS))
	p.replace(0x9D0C0C70, load_address(V0, MISC_LIST), load_address(V0, table))
	last = MISC_STOCK + 4
	p.replace(0x9D0A70D8, [i_type(ADDIU, A2, ZERO, 16)], [i_type(ADDIU, A2, ZERO, last)])     # scroll limit
	p.replace(0x9D0B53B8, [i_type(SLTIU, V0, V0, 16)], [i_type(XORI, V0, V0, 16)])     # "< 16" -> "is not 16"


def add_change_routine(p):
	"""
	Route every knob change through change_routine.

	All 45 callers share the single call replaced here.
	"""
	kinds = bytearray(256)
	for slot in SLOTS:
		kinds[slot] = KIND_SHAPE
	for ident in DESTS:
		if ident not in WITH_SLEW:
			kinds[ident] = KIND_DEST
	code = p.add_words(change_routine(p.add(bytes(kinds))))
	p.replace(0x9D0CC770, [jump(CLAMP_ADD, link=True)], [jump(code, link=True)])


def add_destinations(p):
	"""
	Extend the destination list with LFO1..LFO4 Shape (54-57).

	The stock name table is followed directly by other data, so it moves.
	"""
	names = list(p.read("<54I", DEST_NAMES))
	names += [p.add_text("LFO%d Shape" % (n + 1)) for n in range(4)]
	table = p.add_words(names)
	p.replace(0x9D0BFBE0, load_address(A1, DEST_NAMES), load_address(A1, table))
	for ident in DESTS:
		p.replace(LIMITS + 4 * ident, [SEQ_SLEW if ident in WITH_SLEW else SEQ_SLEW - 1], [57])


def apply_pic32(image):
	"""
	Add the menu entries, the knob rule and the destinations to a mips.Image.

	Must go together with apply_sharc(): the two processors share the parameter numbers.
	"""
	add_parameters(image)
	add_change_routine(image)
	add_destinations(image)
