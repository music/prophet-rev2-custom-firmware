"""
bbd_delay.py -- a warm, drifting BBD delay that replaces the stock BBD Delay effect.

The effect keeps its place, name, knobs, clock sync and modulation destinations. The stock
handlers for time, sync and feedback stay in use.

Same sound as prototypes/effects/new_effects.c, which is easier to read, done 8 half-rate
samples at a time. That is possible because the shortest delay the synth can ask for
(a 16th at 250 BPM) is far longer than one block, so all reading can happen before the
writing.

  Memory   The whole delay memory of the layer is one ring of 32,768 half-rate samples.
  Time     Stock code works out the delay time, clock sync and modulation included, and
           leaves it at TARGET in full-rate samples, at most 65,536. That is one whole
           ring, so no synced time is ever cut short.
  Drift    Advanced once per block; the reading distance moves in a straight line between.
  Filter   Darkness follows the delay time through a small table.
"""

import math

from . import sharc_asm
from .hall_reverb import Hall, half_band
from .layout import BBD_CODE, BBD_RAM
from .sharc_opcodes import jump_words

FS = 22050.0
CODE_AT = BBD_CODE
RAM = BBD_RAM
STATE, SIZE = RAM, 96       # per layer; the names below are offsets in it
POS, NOW, PRESS, LOW_A, LOW_B, SINE, COSINE, DRIFT, DRIFT_TO, SEED, WAIT = range(11)
SIDES = (11, 16)            # per side: distance, release level, two filter stages, low cut
INPUT, OUTPUT = 24, (60, 78)        # recent input at full rate; recent output of each side
SCRATCH = RAM + 2 * SIZE    # values kept during one block
PATH = 8                    # in SCRATCH, per side: reading distance and its change per sample
HALF, READ = SCRATCH + 12, SCRATCH + 20     # 8 input samples; 8 samples read from the ring
TABLES = SCRATCH + 28
TARGET, FEEDBACK = 0xB2F00, 0xB2926         # per layer, kept up to date by the stock handlers
STARTED = 0xB28B0 + 3       # 17 words per layer; stock clears this on every effect change
LEVEL_KNOB = 0xB3B28        # effect level per layer, already smoothed and modulated
LEVEL = 1.346               # +2.6 dB: average distance from the stock BBD (measure_bbd.c)

RING = 32768
LONGEST = 32740.0           # leaves room for the drift
EARLY = 2.5                 # samples the filters and the feedback path add to every repeat
REPEATS = 1.22 * 128 / 127  # stock stores knob / 128
GLIDE = 1 - (1 - 0.0006) ** 8
WANDER = 1 - (1 - 0.00015) ** 8
WAIT_BLOCKS = 750           # 6000 samples between new random targets
TURN = 8 * 2 * math.pi * 0.47 / FS
SINE_DEPTH, WANDER_DEPTH = 12 * 0.9, 12 * 0.6
FLOOR, FOLLOW, OVERSHOOT = 0.02, 0.004, 1.4         # level detectors
LOW_CUT = 0.0214
TABLE_STEP = 1024


def dark_table():
	"""
	Filter coefficient against delay time, one entry per 1024 half-rate samples.

	The exact formula needs a square root and an exponential; the curve is smooth.
	"""
	out = []
	for i in range(RING // TABLE_STEP + 2):
		cutoff = 3600 / math.sqrt(max(i * TABLE_STEP / FS, 0.08) / 0.3)
		out.append(1 - math.exp(-2 * math.pi * min(max(cutoff, 2300.0), 5200.0) / FS))
	return out


class Bbd:
	"""
	Generates the source text and the constant tables of the delay.

	Laid out like hall_reverb.Hall.
	"""

	def __init__(self, level=LEVEL):
		"""
		Generate everything for a given output level.

		The level is a parameter so the raw effect can be measured before it is matched.
		"""
		self.text, self.level = [], level
		press = [FOLLOW * OVERSHOOT, 1 - FOLLOW, FOLLOW * FLOOR]
		self.data, self.names = [], {}
		for name, table in (("half", half_band()), ("dark", dark_table()), ("press", press)):
			self.names[name] = TABLES + len(self.data)
			self.data += table
		self.generate()
		self.ram_end = TABLES + len(self.data)
		self.words, self.listing = sharc_asm.assemble("\n".join(self.text), CODE_AT, self.names)

	def add(self, text):
		"""
		Append source lines.

		Keeps the generating functions readable.
		"""
		self.text += text.strip("\n").split("\n")

	def generate(self):
		"""
		Emit the whole routine in the order it runs.

		I4 holds the layer's variables throughout; other registers do not carry over
		except where a stage says so.
		"""
		self.enter()
		self.move()
		self.halve()
		for side in range(2):
			self.read(side)
			self.expand(side)
		self.write()
		self.twice()
		self.leave()

	SAVED = Hall.SAVED

	def enter(self):
		"""
		Save what the caller expects to keep, work out addresses, start afresh if told to.

		After an effect change the stock code has cleared the delay memory and the STARTED
		word. The delay time then starts at its target instead of gliding there.
		"""
		self.add("MODIFY(I7,-0x16)")
		for at, reg in enumerate(self.SAVED):
			if reg[0] == "R":
				self.add("DM(-0x%x,I6) = %s" % (at + 2, reg))
			else:
				self.add("R2 = %s\nDM(-0x%x,I6) = R2" % (reg, at + 2))
		self.add("""
			I1 = 0x%x
			DM(I1,M6) = R8                  ; input block
			DM(I1,M6) = R12                 ; output block
			R1 = 0x%x
			R1 = R1 + R4
			I0 = R1
			F1 = DM(I0,M5)                  ; effect level
			F2 = %r
			F1 = F1 * F2
			DM(I1,M6) = F1
			R1 = 0x20000
			R1 = R1 * R4 (SSI)
			R2 = 0xc0000
			R2 = R2 + R1
			DM(I1,M6) = R2                  ; delay memory
			R1 = 0x%x
			R1 = R1 + R4
			I0 = R1
			F1 = DM(I0,M5)                  ; feedback, 0 to 1
			F2 = %.9g
			F1 = F1 * F2
			DM(I1,M6) = F1
			R0 = 0x%x
			R0 = R0 * R4 (SSI)
			R5 = 0x%x
			R5 = R5 + R0
			R1 = 0x%x
			R1 = R1 + R4
			I0 = R1
			F3 = DM(I0,M5)                  ; delay time in full-rate samples
			F2 = 0.5
			F3 = F3 * F2
			F2 = %r
			F3 = CLIP F3 BY F2
			F2 = %r
			F3 = F3 - F2                    ; F3 = delay time wanted
			R1 = 0x11
			R1 = R1 * R4 (SSI)
			R0 = 0x%x
			R0 = R0 + R1
			I0 = R0
			I4 = R5
			R2 = DM(I0,M5)
			R2 = PASS R2
			IF NE JUMP running
			R2 = 0x1
			DM(I0,M5) = R2
			I1 = R5
			R0 = 0x0
			DO %d UNTIL cleared
			DM(I1,M6) = R0
			cleared:
			R1 = 0x1
			DM(0x%x,I4) = R1
			R1 = R1 + R4
			DM(0x%x,I4) = R1                ; the two layers wander differently
			F1 = 1.0
			DM(0x%x,I4) = F1
			F1 = %r
			DM(0x%x,I4) = F1
			DM(0x%x,I4) = F1
			DM(0x%x,I4) = F1
			DM(0x%x,I4) = F3
			DM(0x%x,I4) = F3
			DM(0x%x,I4) = F3
			running:""" % (SCRATCH, LEVEL_KNOB, self.level, FEEDBACK, REPEATS, SIZE, STATE, TARGET, LONGEST, EARLY, STARTED,
				SIZE, WAIT, SEED, COSINE, FLOOR, PRESS, SIDES[0] + 1, SIDES[1] + 1, NOW, SIDES[0], SIDES[1]))

	def move(self):
		"""
		Advance the glide of the delay time and both drifts by one block.

		Leaves F12 and F11 = left and right reading distance at the end of the block, and
		stores the filter coefficient for this delay time.
		"""
		self.add("""
			F2 = DM(0x{now:x},I4)
			F3 = F3 - F2
			F1 = {glide:.9g}
			F3 = F3 * F1
			F2 = F2 + F3
			DM(0x{now:x},I4) = F2           ; F2 = delay time now
			F0 = DM(0x{sine:x},I4)
			F1 = DM(0x{cosine:x},I4)
			F3 = {turn:.9g}
			F8 = F0 * F3
			F1 = F1 - F8
			F8 = F1 * F3
			F0 = F0 + F8
			DM(0x{sine:x},I4) = F0
			DM(0x{cosine:x},I4) = F1
			R8 = DM(0x{wait:x},I4)
			R9 = 0x1
			R8 = R8 - R9
			DM(0x{wait:x},I4) = R8
			IF GT JUMP waiting
			R8 = {blocks}
			DM(0x{wait:x},I4) = R8
			R8 = DM(0x{seed:x},I4)
			R9 = 196314165
			R8 = R8 * R9 (SSI)
			R9 = 907633515
			R8 = R8 + R9
			DM(0x{seed:x},I4) = R8
			F8 = FLOAT R8
			F9 = 4.656612873e-10
			F8 = F8 * F9
			DM(0x{to:x},I4) = F8
			waiting:
			F8 = DM(0x{to:x},I4)
			F9 = DM(0x{drift:x},I4)
			F8 = F8 - F9
			F10 = {wander:.9g}
			F8 = F8 * F10
			F9 = F9 + F8
			DM(0x{drift:x},I4) = F9
			F3 = {sine_depth:.9g}
			F0 = F0 * F3
			F1 = F1 * F3
			F3 = {wander_depth:.9g}
			F9 = F9 * F3
			F12 = F2 + F0
			F12 = F12 + F9
			F11 = F2 + F1
			F11 = F11 - F9
			F0 = {step:.9g}
			F0 = F2 * F0
			R1 = TRUNC F0
			F3 = FLOAT R1
			F0 = F0 - F3
			R3 = dark
			R1 = R1 + R3
			I0 = R1
			F2 = DM(I0,M6)
			F3 = DM(I0,M5)
			F3 = F3 - F2
			F3 = F3 * F0
			F2 = F2 + F3
			I5 = 0x{scratch:x}
			DM(0x5,I5) = F2                 ; filter before the delay
			F3 = 1.25
			F2 = F2 * F3
			DM(0x6,I5) = F2                 ; and after it""".format(now=NOW, glide=GLIDE, sine=SINE, cosine=COSINE, turn=TURN,
				wait=WAIT, blocks=WAIT_BLOCKS, seed=SEED, to=DRIFT_TO, drift=DRIFT, wander=WANDER, sine_depth=SINE_DEPTH,
				wander_depth=WANDER_DEPTH, step=1 / TABLE_STEP, scratch=SCRATCH))
		for side, reg in enumerate(("F12", "F11")):
			self.add("""
				F2 = DM(0x{0:x},I4)
				DM(0x{0:x},I4) = {1}
				F3 = {1} - F2
				F1 = 0.125
				F3 = F3 * F1
				F2 = F2 + F3
				DM(0x{2:x},I5) = F2
				DM(0x{3:x},I5) = F3""".format(SIDES[side], reg, PATH + 2 * side, PATH + 1 + 2 * side))

	def shift(self, start, keep, new):
		"""
		Move the last `keep` samples of a history buffer to its front.

		Room for `new` samples follows them.
		"""
		name = "shift%d" % start
		self.add("""
			R1 = I4
			R0 = 0x%x
			R0 = R0 + R1
			I1 = R0
			R0 = 0x%x
			R0 = R0 + R1
			I0 = R0
			DO %d UNTIL %s
			R0 = DM(I0,M6)
			DM(I1,M6) = R0
			%s:""" % (start, start + new, keep, name, name))

	def halve(self):
		"""
		Make the input mono and bring it down to half the rate.

		The filter's non-zero taps lie on every second sample either side of the middle.
		"""
		self.shift(INPUT, 20, 16)
		self.add("""
			R0 = DM(0x0,I5)
			I2 = R0
			R1 = 0x10
			R0 = R0 + R1
			I3 = R0
			F2 = 0.5
			DO 16 UNTIL mono
			F0 = DM(I2,M6)
			F1 = DM(I3,M6)
			F0 = F0 + F1
			F0 = F0 * F2
			DM(I1,M6) = F0
			mono:
			R1 = I4
			R0 = 0x%x
			R0 = R0 + R1
			I2 = R0                         ; middle of the filter
			R1 = 0x1
			R2 = R0 + R1
			I0 = R2
			R2 = R0 - R1
			I1 = R2
			I3 = half
			F4 = DM(I3,M6)
			F5 = DM(I3,M6)
			F6 = DM(I3,M6)
			F7 = DM(I3,M6)
			F10 = DM(I3,M6)
			F11 = 0.5
			I3 = 0x%x
			M0 = 0x2
			M1 = -0x6
			M2 = -0x2
			M3 = 0xa
			DO 8 UNTIL halved
			F9 = DM(I2,M0)
			F9 = F9 * F11, F8 = DM(I0,M0)
			F1 = DM(I1,M2)
			F0 = F8 + F1, F8 = DM(I0,M0)
			F12 = F0 * F4, F1 = DM(I1,M2)
			F0 = F8 + F1, F8 = DM(I0,M0)
			F12 = F0 * F5, F9 = F9 + F12, F1 = DM(I1,M2)
			F0 = F8 + F1, F8 = DM(I0,M0)
			F12 = F0 * F6, F9 = F9 + F12, F1 = DM(I1,M2)
			F0 = F8 + F1, F8 = DM(I0,M1)
			F12 = F0 * F7, F9 = F9 + F12, F1 = DM(I1,M3)
			F0 = F8 + F1
			F9 = F9 + F12
			F12 = F0 * F10
			F9 = F9 + F12
			DM(I3,M6) = F9
			halved:""" % (INPUT + 11, HALF))

	def read(self, side):
		"""
		Read 8 samples from the ring at one side's drifting distance.

		Between two stored samples a straight line is used.
		"""
		self.add("""
			F2 = DM(0x{0:x},I5)
			F3 = DM(0x{1:x},I5)
			R15 = DM(0x{2:x},I4)
			R14 = DM(0x3,I5)
			R13 = 0x7fff
			R9 = 0x1
			I2 = 0x{3:x}
			DO 8 UNTIL read{4}
			R0 = TRUNC F2
			F1 = FLOAT R0
			F8 = F2 - F1
			R0 = R15 - R0
			R0 = R0 AND R13
			R1 = R0 - R9
			R0 = R0 + R14
			I0 = R0
			R1 = R1 AND R13
			R1 = R1 + R14
			I1 = R1
			R15 = R15 + R9
			F2 = F2 + F3
			F12 = DM(I0,M5)
			F1 = DM(I1,M5)
			F1 = F1 - F12
			F1 = F1 * F8
			F12 = F12 + F1
			DM(I2,M6) = F12
			read{4}:""".format(PATH + 2 * side, PATH + 1 + 2 * side, POS, READ, side))

	def expand(self, side):
		"""
		Undo the squeeze, soften and cut the rumble; the result joins the side's history.

		F9 = level, F10 and F11 = filter stages, F12 = what the low cut removes.
		"""
		at = SIDES[side] + 1
		self.shift(OUTPUT[side], 10, 8)
		self.add("""
			I0 = 0x{read:x}
			F9 = DM(0x{0:x},I4)
			F10 = DM(0x{1:x},I4)
			F11 = DM(0x{2:x},I4)
			F12 = DM(0x{3:x},I4)
			F4 = DM(0x6,I5)
			F5 = {follow}
			F6 = {overshoot}
			F7 = {floor}
			F3 = {low_cut}
			DO 8 UNTIL expanded{side}
			F0 = DM(I0,M6)
			F8 = F0 * F9
			F1 = ABS F0
			F1 = F1 * F6
			F1 = F1 + F7
			F1 = F1 - F9
			F1 = F1 * F5
			F9 = F9 + F1
			F1 = F8 - F10
			F1 = F1 * F4
			F10 = F10 + F1
			F1 = F10 - F11
			F1 = F1 * F4
			F11 = F11 + F1
			F1 = F11 - F12
			F1 = F1 * F3
			F12 = F12 + F1
			F1 = F11 - F12
			DM(I1,M6) = F1
			expanded{side}:
			DM(0x{0:x},I4) = F9
			DM(0x{1:x},I4) = F10
			DM(0x{2:x},I4) = F11
			DM(0x{3:x},I4) = F12""".format(at, at + 1, at + 2, at + 3, read=READ, follow=FOLLOW, overshoot=OVERSHOOT, floor=FLOOR,
				low_cut=LOW_CUT, side=side))

	def reciprocal(self, out, of):
		"""
		out = 1 / of, with F6 = 2.0; changes F0.

		The chip only gives a rough first guess; two rounds make it exact.
		"""
		self.add("%s = RECIPS %s" % (out, of))
		for _ in range(2):
			self.add("""
				F0 = {1} * {0}
				F0 = F6 - F0
				{0} = {0} * F0""".format(out, of))

	def write(self):
		"""
		Add the repeats to the input, squeeze, soften, saturate and store.

		The repeats come from the left side only: the sides drift apart, so their average
		would cancel. F9 = squeeze level, F10 and F11 = filter stages.
		"""
		self.add("""
			R1 = I4
			R0 = 0x%x
			R0 = R0 + R1
			I1 = R0                         ; left output, one sample late
			I0 = 0x%x
			R0 = DM(0x3,I5)
			R1 = DM(0x%x,I4)
			R0 = R0 + R1
			I2 = R0
			I3 = press
			M0 = -0x2
			F9 = DM(0x%x,I4)
			F10 = DM(0x%x,I4)
			F11 = DM(0x%x,I4)
			F4 = DM(0x5,I5)
			F5 = DM(0x4,I5)
			F6 = 2.0
			F7 = 27.0
			F13 = 9.0
			F14 = 0.08
			F15 = 2.4
			DO 8 UNTIL written
			F0 = DM(I1,M6)
			F0 = F0 * F5
			F8 = DM(I0,M6)
			F8 = F8 + F0""" % (OUTPUT[0] + 9, HALF, POS, PRESS, LOW_A, LOW_B))
		self.reciprocal("F12", "F9")
		self.add("""
			F8 = F8 * F12
			F1 = F8 - F10
			F1 = F1 * F4
			F10 = F10 + F1
			F1 = F10 - F11
			F1 = F1 * F4
			F11 = F11 + F1
			F1 = F11 * F11
			F1 = F1 * F14
			F1 = F11 + F1
			F1 = CLIP F1 BY F15
			F2 = F1 * F1
			F3 = F2 + F7
			F2 = F2 * F13
			F2 = F2 + F7
			F1 = F1 * F3""")
		self.reciprocal("F3", "F2")
		self.add("""
			F1 = F1 * F3
			DM(I2,M6) = F1
			F8 = ABS F1
			F1 = DM(I3,M6)
			F8 = F8 * F1
			F1 = DM(I3,M6)
			F9 = F9 * F1
			F1 = DM(I3,M0)
			F9 = F9 + F8
			F9 = F9 + F1
			written:
			DM(0x%x,I4) = F9
			DM(0x%x,I4) = F10
			DM(0x%x,I4) = F11
			R0 = DM(0x%x,I4)
			R1 = 0x8
			R0 = R0 + R1
			R1 = 0x7fff
			R0 = R0 AND R1
			DM(0x%x,I4) = R0""" % (PRESS, LOW_A, LOW_B, POS, POS))

	def twice(self):
		"""
		Bring both sides back to full rate at the output level.

		Every other output sample is a stored one; the filter fills in those between.
		"""
		self.add("""
			R0 = DM(0x1,I5)
			I3 = R0
			F11 = DM(0x2,I5)
			F2 = F11 + F11
			I0 = half
			F4 = DM(I0,M6)
			F5 = DM(I0,M6)
			F6 = DM(I0,M6)
			F7 = DM(I0,M6)
			F10 = DM(I0,M6)
			M0 = -0x3
			M1 = 0x5""")
		for side in range(2):
			self.add("""
				R1 = I4
				R0 = 0x{1:x}
				R0 = R0 + R1
				I2 = R0
				I1 = R0
				R1 = 0x1
				R0 = R0 + R1
				I0 = R0
				DO 8 UNTIL doubled{0}
				F9 = DM(I2,M6)
				F9 = F9 * F11, F8 = DM(I0,M6)
				DM(I3,M6) = F9
				F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M6)
				F9 = F0 * F4, F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M6)
				F12 = F0 * F5, F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M6)
				F12 = F0 * F6, F9 = F9 + F12, F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M0)
				F12 = F0 * F7, F9 = F9 + F12, F1 = DM(I1,M1)
				F0 = F8 + F1
				F9 = F9 + F12
				F12 = F0 * F10
				F9 = F9 + F12
				F9 = F9 * F2
				DM(I3,M6) = F9
				doubled{0}:""".format(side, OUTPUT[side] + 5))

	def leave(self):
		"""
		Restore the caller's registers and return.

		The last three instructions are how every compiled function in the synth returns.
		"""
		self.add("I12 = DM(M7,I6)")
		for at, reg in enumerate(self.SAVED):
			self.add("%s = DM(-0x%x,I6)" % (reg, at + 2))
		self.add("JUMP (M14,I12) (DB)\nRFRAME\nNOP")


STOCK_BBD = 0x124E0B                    # stock BBD, audio routine
STOCK_BBD_OLD = (0x1607, 0xFFFF, 0xFFE6)        # its first instruction: reserve stack space


def apply(program):
	"""
	Add the delay to a SharcProgram; returns its listing.

	The first instruction of the stock BBD jumps to ours.
	"""
	bbd = Bbd()
	program.replace_code(STOCK_BBD, STOCK_BBD_OLD, jump_words(STOCK_BBD, CODE_AT))
	program.add_code(CODE_AT, bbd.words)
	program.add_data(TABLES, bbd.data)
	program.add_zeros(RAM, TABLES - RAM)
	return bbd.listing
