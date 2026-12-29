"""
hall_reverb.py -- a hall reverb that replaces the stock Reverb effect.

The effect keeps its place, name, knobs, mix and modulation destinations.

Same sound as prototypes/effects/new_effects.c, which is easier to read, reorganised to be
cheap: every stage handles 8 half-rate samples in its own loop, which is possible because
no delay in the hall is shorter than that.

  Memory   All delay lines share one ring of N words in the layer's delay memory. The ring
           position moves 8 words per block; each line writes at a fixed distance W from it
           and reads W - delay. The first words are mirrored after the end once per block,
           so the loops never test for the end of the ring.
  Latency  The two rate converters read 8 samples late. The pre-delay and the early
           reflections are 16 samples shorter to make up for it.
  Knobs    Stock code already works out "knob + modulation" for both. The coefficients are
           recalculated from those every block, so modulation is as smooth as in stock and
           the cost never varies.
  Drift    Each line's sine advances once per block, and the delay moves in a straight
           line between two points.
"""

import math

from . import sharc_asm
from .layout import HALL_CODE, HALL_RAM
from .sharc_opcodes import jump_words

FS = 22050.0
CODE_AT = HALL_CODE
RAM = HALL_RAM
STATE = RAM                 # 32 words per layer: position, filters, then sine, cosine, filter per line
SCRATCH = RAM + 0x40        # values kept during one block
EARLY, FEED, SIDE = RAM + 0x50, RAM + 0x60, RAM + 0x70      # 16 words each: left, then right
MIX = RAM + 0x80            # 8 samples of each of the 8 lines
TABLES = RAM + 0xC0
STOCK_STATE = 0xB2BE2       # the stock reverb's variables, 63 words per layer
DECAY, TONE, STARTED = "0x8", "0x11", "0x19"    # the ones used here; stock clears the last on every effect change
LEVEL_KNOB = 0xB3B28        # effect level per layer, already smoothed and modulated
LEVEL = 1.0                 # already within 0.1 dB of the stock reverb on average (measure_hall.c)

LINE = (1481, 1733, 1987, 2243, 2549, 2837, 3121, 3449)
INNER = (331, 383, 439, 491, 563, 617, 677, 743)
SMEAR = ((113, 241, 397), (131, 263, 421))
EARLY_MS = ((19.1, 27.3, 34.9, 43.7, 52.1, 61.3, 73.9, 88.7), (21.7, 29.9, 37.3, 46.1, 55.7, 65.9, 77.3, 92.9))
EARLY_GAIN = (0.62, -0.55, 0.50, 0.44, -0.39, 0.34, -0.29, 0.24)
PREDELAY_MS = 32.0
EARLY_LINE = 2100
DEPTH = 9.0
LATE = 8                    # how late each rate converter reads
GUARD = 18                  # mirrored words; the longest read runs 17 past its start
POLE_STEPS = 57

# exp(-q) = p(q)^8 for q in 0..2.8, p fitted with p(0) = 1; relative error below 1e-6
EXP = [c / 8 ** (i + 1) for i, c in enumerate((-0.99999144, 0.4997722, -0.16473853, 0.03506729))]


def half_band():
	"""
	The five coefficients of the rate-converter filter, as the prototype computes them.

	Every other tap of this filter is zero, which is what makes half-rate cheap.
	"""
	h = []
	for k in range(5):
		n = 2 * k + 1
		h.append(math.sin(math.pi * n / 2) / (math.pi * n) * (0.54 + 0.46 * math.cos(math.pi * n / 11)))
	return [x * 0.5 / (2 * sum(h)) for x in h]


def pole_table():
	"""
	Filter coefficient of a line, against how much faster its highs fade than its lows.

	Entry i is for a power ratio of exp(-i/4) at 5 kHz. The exact formula needs a square
	root per line and block; the curve is smooth, so straight lines between entries do.
	"""
	c, out = math.cos(2 * math.pi * 5000 / FS), [0.0]
	for i in range(1, POLE_STEPS):
		w = math.exp(-i / 4)
		b = (1 - w * c) / (1 - w)
		out.append(b - math.sqrt(b * b - 1))
	return out


class Ring:
	"""
	Lays out the delay lines in the ring and hands out read and write offsets.

	Keeps the whole memory map in one place, so an overlap cannot be typed in by hand.
	"""

	def __init__(self):
		"""
		Give each line its longest delay plus one block, on 8-word boundaries.

		A write that starts on a multiple of 8 can never run past the end of the ring.
		"""
		self.write, end = {}, 0
		lines = [(n + s, 18) for n in ("even", "odd", "out") for s in "01"]
		lines += [("early" + s, EARLY_LINE) for s in "01"]
		lines += [("smear%d%d" % (s, k), SMEAR[s][k]) for s in range(2) for k in range(3)]
		lines += [("line%d" % i, n + 2) for i, n in enumerate(LINE)]
		lines += [("inner%d" % i, n) for i, n in enumerate(INNER)]
		self.longest = dict(lines)
		for name, longest in lines:
			self.write[name] = (end + longest + 7) // 8 * 8
			end = self.write[name] + 8
		self.size = end
		assert self.size + GUARD <= 32768

	def read(self, name, delay):
		"""
		Offset of the sample written `delay` samples before the one being written now.

		Delays under 8 would need samples of the current block, which are not there yet.
		"""
		assert LATE <= delay <= self.longest[name], (name, delay)
		return self.write[name] - delay


class Hall:
	"""
	Generates the source text and the constant tables of the reverb.

	Offsets are consumed through one pointer (I5) in exactly the order the code asks for
	them, so ptr() emits the instructions and records the constant together.
	"""

	def __init__(self, level=LEVEL):
		"""
		Generate everything for a given output level.

		The level is a parameter so the raw effect can be measured before it is matched.
		"""
		self.ring, self.text, self.offsets, self.level = Ring(), [], [], level
		self.half, self.poles = half_band(), pole_table()
		exp = [EXP[3], EXP[2], EXP[1], EXP[0], 1.0]
		self.start = [0.0] * 8
		for i in range(8):
			self.start += [math.sin(i * 2.4), math.cos(i * 2.4), 0.0]
		self.gains = [0.45 * g for g in EARLY_GAIN]
		fixed = self.half + exp + self.poles + self.start + self.gains
		at, self.names = TABLES, {}
		for name, table in (("half", self.half), ("exp", exp), ("poles", self.poles), ("start", self.start),
				("gains", self.gains)):
			self.names[name] = at
			at += len(table)
		self.names["offsets"] = at
		self.names["ring"] = self.ring.size
		self.generate()
		self.data = fixed + self.offsets
		self.ram_end = TABLES + len(self.data)
		self.words, self.listing = sharc_asm.assemble("\n".join(self.text), CODE_AT, self.names)

	def add(self, text):
		"""
		Append source lines.

		Keeps the generating functions readable.
		"""
		self.text += text.strip("\n").split("\n")

	def ptr(self, index, offset):
		"""
		Point an index register at the next constant offset from the ring position.

		R13 = ring position as an address, R14 = end of the ring, R15 = its length.
		"""
		self.offsets.append(offset)
		self.add("""
			R0 = DM(I5,M6)
			R0 = R0 + R13
			COMP(R0, R14)
			IF GE R0 = R0 - R15
			%s = R0""" % index)

	def exponential(self):
		"""
		F8 = exp(-F0) for F0 from 0 to 2.8; changes F1 and I0.

		A short polynomial raised to the 8th power, because the chip has no such instruction.
		"""
		self.add("""
			I0 = exp
			F8 = DM(I0,M6)
			F8 = F8 * F0, F1 = DM(I0,M6)
			F8 = F8 + F1
			F8 = F8 * F0, F1 = DM(I0,M6)
			F8 = F8 + F1
			F8 = F8 * F0, F1 = DM(I0,M6)
			F8 = F8 + F1
			F8 = F8 * F0, F1 = DM(I0,M6)
			F8 = F8 + F1
			F8 = F8 * F8
			F8 = F8 * F8
			F8 = F8 * F8""")

	def generate(self):
		"""
		Emit the whole routine in the order it runs.

		Each stage is a method of its own; registers do not carry over except R13-R15, I5
		and the values parked in SCRATCH.
		"""
		self.enter()
		self.knobs()
		self.advance()
		self.halve()
		self.reflections()
		self.smear()
		self.lines()
		self.mix()
		self.feedback()
		self.twice()
		self.leave()

	SAVED = ("M0", "M1", "M2", "M3", "I0", "I1", "I2", "I3", "I5",
		"R3", "R5", "R6", "R7", "R9", "R10", "R11", "R13", "R14", "R15")

	def enter(self):
		"""
		Save what the caller expects to keep, then work out this layer's addresses.

		The registers saved are the ones the stock reverb saves. After an effect change the
		stock code has cleared the delay memory and the STARTED word; the filters and drift
		are then reset here.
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
			R2 = 0x3f
			R2 = R2 * R4 (SSI)
			R1 = 0x%x
			R1 = R1 + R2
			I4 = R1                         ; stock reverb variables of this layer
			R0 = 0x20
			R0 = R0 * R4 (SSI)
			R5 = 0x%x
			R5 = R5 + R0                    ; our own
			R1 = 0x20000
			R1 = R1 * R4 (SSI)
			R13 = 0xc0000
			R13 = R13 + R1                  ; delay memory
			R2 = DM(%s,I4)
			R2 = PASS R2
			IF NE JUMP running
			R2 = 0x1
			DM(%s,I4) = R2
			I0 = start
			I1 = R5
			DO 32 UNTIL started
			R0 = DM(I0,M6)
			DM(I1,M6) = R0
			started:
			running:""" % (SCRATCH, LEVEL_KNOB, self.level, STOCK_STATE, STATE, STARTED, STARTED))

	def knobs(self):
		"""
		Turn the two knob values into the numbers the later stages need.

		F10 = loss per second of delay, F11 = pole table position per unit of loss, and the
		coefficient of the final tone filter. The formulas are the prototype's.
		"""
		self.add("""
			F9 = DM(%s,I4)                  ; tone, 0 to 12700
			F0 = DM(%s,I4)                  ; decay, 0 to 0.85
			F1 = %.9g
			F0 = F0 * F1""" % (TONE, DECAY, math.log(13) / 0.85))
		self.exponential()
		self.add("""
			F1 = %.9g
			F10 = F8 * F1
			F1 = %.9g
			F12 = F9 * F1
			F1 = 0.18
			F12 = F12 + F1                  ; fade time of the highs / fade time of the lows
			F2 = RECIPS F12
			F3 = 2.0
			F1 = F12 * F2
			F1 = F3 - F1
			F2 = F2 * F1
			F1 = F12 * F2
			F1 = F3 - F1
			F2 = F2 * F1                    ; its reciprocal
			F1 = 1.0
			F2 = F2 - F1
			F1 = 8.0
			F11 = F2 * F1
			F1 = %.9g
			F0 = F9 * F1
			F1 = %.9g
			F0 = F0 + F1""" % (3 * math.log(10) / 0.9, 0.5 / 12700, -math.log(3.2) / 12700, math.log(3.2)))
		self.exponential()
		self.add("""
			F1 = %.9g
			F0 = F8 * F1""" % (2 * math.pi * 9600 / FS))
		self.exponential()
		self.add("""
			F1 = 1.0
			F1 = F1 - F8
			I4 = 0x%x
			DM(0x3,I4) = F1                 ; tone filter
			DM(0x4,I4) = F10
			DM(0x5,I4) = F11""" % SCRATCH)

	def advance(self):
		"""
		Set up the ring registers and mirror the start of the ring after its end.

		Once per block is enough: everything read in this block was written before it.
		"""
		self.add("""
			I0 = R5
			R3 = DM(I0,M5)
			R15 = ring
			R14 = R13 + R15
			I0 = R13
			I1 = R14
			DO %d UNTIL mirrored
			R0 = DM(I0,M6)
			DM(I1,M6) = R0
			mirrored:
			R13 = R13 + R3
			DM(0x6,I4) = R5
			DM(0x7,I4) = R13
			DM(0x8,I4) = R14
			I5 = offsets""" % GUARD)

	def window(self, line):
		"""
		Point I0 and I1 at the two middle taps of the filter window over a line.

		The window's start is wrapped as one piece, so walking down cannot leave the ring.
		"""
		self.ptr("I1", self.ring.read(line, LATE + 9))
		self.add("""
			I0 = R0
			MODIFY(I1,0x4)
			MODIFY(I0,0x5)""")

	def halve(self):
		"""
		Bring the input down to half the rate, remove rumble and feed the early lines.

		Even and odd input samples go to separate lines: the filter's non-zero taps all fall
		on the even ones and its centre on the odd ones.
		"""
		self.add("I2 = DM(0x0,I4)")
		for side in "01":
			self.ptr("I0", self.ring.write["even" + side])
			self.ptr("I1", self.ring.write["odd" + side])
			self.add("""
				DO 8 UNTIL split{0}
				R0 = DM(I2,M6)
				DM(I0,M6) = R0
				R0 = DM(I2,M6)
				DM(I1,M6) = R0
				split{0}:""".format(side))
		self.add("""
			I0 = half
			F4 = DM(I0,M6)
			F5 = DM(I0,M6)
			F6 = DM(I0,M6)
			F7 = DM(I0,M6)
			F10 = DM(I0,M6)
			F11 = 0.5
			F2 = 0.0157
			M0 = -0x3
			M1 = 0x5
			R0 = DM(0x6,I4)
			I4 = R0""")
		for side in "01":
			self.window("even" + side)
			self.ptr("I2", self.ring.read("odd" + side, LATE + 5))
			self.ptr("I3", self.ring.write["early" + side])
			self.add("""
				F3 = DM(0x{1},I4)
				DO 8 UNTIL halved{0}
				F9 = DM(I2,M6)
				F9 = F9 * F11, F8 = DM(I0,M6)
				F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M6)
				F12 = F0 * F4, F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M6)
				F12 = F0 * F5, F9 = F9 + F12, F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M6)
				F12 = F0 * F6, F9 = F9 + F12, F1 = DM(I1,M7)
				F0 = F8 + F1, F8 = DM(I0,M0)
				F12 = F0 * F7, F9 = F9 + F12, F1 = DM(I1,M1)
				F0 = F8 + F1
				F9 = F9 + F12
				F12 = F0 * F10
				F9 = F9 + F12
				F1 = F9 - F3
				F1 = F1 * F2
				F3 = F3 + F1
				F9 = F9 - F3
				DM(I3,M6) = F9
				halved{0}:
				DM(0x{1},I4) = F3""".format(side, 1 + int(side)))

	def reflections(self):
		"""
		Add up the eight early reflections of each side, four per loop.

		Every second one comes from the other side. Gains include the 0.45 at which the
		reflections enter the output.
		"""
		shift = 1 + 2 * LATE                # the prototype reads after writing; and see "Latency"
		self.add("I3 = gains")
		for group in range(2):
			if group:
				self.add("I3 = 0x%x" % (self.names["gains"] + 4))
			self.add("""
				F4 = DM(I3,M6)
				F5 = DM(I3,M6)
				F6 = DM(I3,M6)
				F7 = DM(I3,M6)""")
			for side in range(2):
				for k in range(4):
					tap = group * 4 + k
					delay = int(EARLY_MS[side][tap] * FS / 1000) - shift
					self.ptr("I%d" % k, self.ring.read("early%d" % (1 - side if tap & 1 else side), delay))
				self.add("I4 = 0x%x\nDO 8 UNTIL taps%d%d" % (EARLY + 8 * side, group, side))
				if group:
					self.add("""
						F0 = DM(I0,M6)
						F8 = DM(I4,M5)
						F12 = F0 * F4, F0 = DM(I1,M6)
						F12 = F0 * F5, F8 = F8 + F12, F0 = DM(I2,M6)""")
				else:
					self.add("""
						F0 = DM(I0,M6)
						F8 = F0 * F4, F0 = DM(I1,M6)
						F12 = F0 * F5, F0 = DM(I2,M6)""")
				self.add("""
					F12 = F0 * F6, F8 = F8 + F12, F0 = DM(I3,M6)
					F12 = F0 * F7, F8 = F8 + F12
					F8 = F8 + F12
					DM(I4,M6) = F8
					taps%d%d:""" % (group, side))

	def smear(self):
		"""
		Pre-delay, then three all-pass stages per side, leaving the result in FEED.

		All-pass stages spread a sound in time without colouring it.
		"""
		self.add("F4 = 0.62")
		for side in range(2):
			self.ptr("I0", self.ring.read("early%d" % side, int(PREDELAY_MS * FS / 1000) - 1 - 2 * LATE))
			for k in range(3):
				name = "smear%d%d" % (side, k)
				if k:
					self.add("I0 = 0x%x" % (FEED + 8 * side))
				self.ptr("I1", self.ring.read(name, SMEAR[side][k]))
				self.ptr("I2", self.ring.write[name])
				self.add("""
					I3 = 0x%x
					F0 = DM(I1,M6)
					DO 8 UNTIL %s
					F1 = F0 * F4, F8 = DM(I0,M6)
					F8 = F8 - F1
					F1 = F8 * F4, DM(I2,M6) = F8
					F1 = F0 + F1, F0 = DM(I1,M6)
					DM(I3,M6) = F1
					%s:""" % (FEED + 8 * side, name, name))

	def lines(self):
		"""
		The eight long delays: drifting read, inner all-pass, loss of highs, overall loss.

		F2 = position between two stored samples, F3 = its change per sample, F5 and F7 =
		loss filter, F6 = gain, F9 = the older of the two samples.
		"""
		self.add("""
			I4 = 0x%x
			F10 = DM(0x4,I4)
			F11 = DM(0x5,I4)
			F4 = 0.5
			R0 = DM(0x6,I4)
			I4 = R0
			MODIFY(I4,0x8)
			I3 = 0x%x
			DO 8 UNTIL lines
			F0 = DM(I5,M6)                  ; delay of the whole loop in seconds
			F0 = F0 * F10""" % (SCRATCH, MIX))
		self.exponential()
		self.add("""
			R6 = R8
			F1 = F0 * F11
			R2 = TRUNC F1
			F3 = FLOAT R2
			F1 = F1 - F3
			R3 = poles
			R2 = R2 + R3
			I1 = R2
			F2 = DM(I1,M6)
			F3 = DM(I1,M5)
			F3 = F3 - F2
			F3 = F3 * F1
			F5 = F2 + F3
			F2 = DM(I4,M6)                  ; sine
			F1 = DM(I4,M7)                  ; cosine
			F3 = DM(I5,M6)
			F8 = F1 * F3
			F8 = F2 + F8
			F12 = F8 * F3
			F1 = F1 - F12
			DM(I4,M6) = F8
			DM(I4,M6) = F1
			F7 = DM(I4,M5)
			F3 = F8 - F2
			F1 = %.9g
			F3 = F3 * F1
			F1 = %.9g
			F2 = F2 * F1
			F1 = DM(I5,M6)
			F2 = F2 + F1                    ; delay at the start of the block
			R1 = TRUNC F2
			F8 = FLOAT R1
			F2 = F2 - F8
			R0 = DM(I5,M6)
			R0 = R0 - R1
			R0 = R0 + R13
			COMP(R0, R14)
			IF GE R0 = R0 - R15
			I0 = R0""" % (DEPTH / 16, DEPTH / 2))
		for i in range(8):
			w = 2 * math.pi * (0.31 + 0.083 * i) / FS
			self.offsets += [(LINE[i] + INNER[i]) / FS, 2 * math.sin(4 * w), LINE[i] - DEPTH / 2,
				self.ring.write["line%d" % i] - 1, self.ring.read("inner%d" % i, INNER[i]), self.ring.write["inner%d" % i]]
		kept = self.offsets
		self.offsets = []                   # inside the loop the constants repeat per line, as listed above
		self.ptr("I1", 0)
		self.ptr("I2", 0)
		self.offsets = kept
		self.add("""
			F9 = DM(I0,M6)
			DO 8 UNTIL line
			F8 = DM(I0,M6)
			F1 = F9 - F8, R9 = R8
			F1 = F1 * F2, F0 = DM(I1,M6)
			F8 = F8 + F1
			F1 = F0 * F4
			F8 = F8 - F1
			F1 = F8 * F4, DM(I2,M6) = F8
			F0 = F0 + F1
			F7 = F7 - F0
			F7 = F7 * F5
			F7 = F7 + F0
			F1 = F7 * F6
			F2 = F2 + F3, DM(I3,M6) = F1
			line:
			DM(I4,M6) = F7
			NOP
			lines:""")

	def mix(self):
		"""
		Take the two outputs from the lines, then mix all eight into each other.

		The mix is a fast Hadamard transform: twelve sum-and-difference pairs. Its first
		round already yields most of the output sums.
		"""
		self.add("""
			I0 = 0x{0:x}
			I1 = 0x{0:x}
			I2 = 0x{1:x}
			I3 = 0x{2:x}
			M0 = 0x8
			M1 = -0x37
			DO 8 UNTIL mixed
			F0 = DM(I0,M0)
			F1 = DM(I0,M0)
			F2 = DM(I0,M0)
			F3 = DM(I0,M0)
			F4 = DM(I0,M0)
			F8 = F0 + F2, F10 = F0 - F2, F5 = DM(I0,M0)
			F9 = F1 + F3, F11 = F1 - F3, F6 = DM(I0,M0)
			F12 = F4 + F6, F14 = F4 - F6, F7 = DM(I0,M1)
			F13 = F5 + F7, F15 = F5 - F7
			F0 = F1 - F5
			F1 = F2 - F6
			F7 = 0.6
			F0 = F0 * F7
			F1 = F1 * F7
			F2 = F8 + F12, F3 = F8 - F12
			F4 = F9 + F13, F5 = F9 - F13
			F6 = F10 + F14, F8 = F10 - F14
			F9 = F11 + F15, F10 = F11 - F15
			F0 = F0 + F6
			F1 = F1 + F9
			F11 = F2 + F4, F12 = F2 - F4, DM(I2,M6) = F0
			F13 = F6 + F9, F14 = F6 - F9, DM(I3,M6) = F1
			F15 = F3 + F5, F7 = F3 - F5, DM(I1,M0) = F11
			F9 = F8 + F10, F10 = F8 - F10, DM(I1,M0) = F12
			DM(I1,M0) = F13
			DM(I1,M0) = F14
			DM(I1,M0) = F15
			DM(I1,M0) = F7
			DM(I1,M0) = F9
			DM(I1,M1) = F10
			mixed:""".format(MIX, SIDE, SIDE + 8))
		self.ring_registers()

	def ring_registers(self):
		"""
		Recalculate R13-R15 after a stage that needed every register.

		Cheaper than saving them, because the layer's variables hold the position.
		"""
		self.add("""
			I4 = 0x{0:x}
			R13 = DM(0x7,I4)
			R15 = ring
			R14 = DM(0x8,I4)""".format(SCRATCH))

	def feedback(self):
		"""
		Write the mixed lines plus the new sound back into the eight delays.

		0.35355339 keeps the mix from gaining energy. Lines take left and right in turn,
		with alternating sign in pairs.
		"""
		self.add("""
			F4 = 0.35355339
			I0 = 0x%x
			F0 = DM(I0,M6)
			DO 8 UNTIL fed""" % MIX)
		for i in range(8):
			self.offsets += [FEED + 8 * (i & 1), -0.5 if i & 2 else 0.5, self.ring.write["line%d" % i]]
		kept = self.offsets
		self.offsets = []
		self.add("R1 = DM(I5,M6)\nI1 = R1\nF5 = DM(I5,M6)\nR3 = R0")
		self.ptr("I2", 0)
		self.offsets = kept
		self.add("""
			R0 = R3
			DO 8 UNTIL feed
			F8 = F0 * F4, F1 = DM(I1,M6)
			F12 = F1 * F5, F0 = DM(I0,M6)
			F8 = F8 + F12
			DM(I2,M6) = F8
			feed:
			NOP
			NOP
			fed:""")

	def twice(self):
		"""
		Join reflections and tail, darken them, and bring the result back to full rate.

		Every other output sample is a stored one; the filter fills in those between.
		"""
		self.add("""
			F5 = DM(0x3,I4)
			F4 = 0.5""")
		self.add("R0 = DM(0x6,I4)\nI3 = R0")
		for side in range(2):
			self.ptr("I2", self.ring.write["out%d" % side])
			self.add("""
				I0 = 0x{1:x}
				I1 = 0x{2:x}
				F7 = DM(0x{3},I3)
				DO 8 UNTIL toned{0}
				F0 = DM(I0,M6)
				F1 = DM(I1,M6)
				F1 = F1 * F4
				F0 = F0 + F1
				F0 = F0 - F7
				F0 = F0 * F5
				F7 = F7 + F0
				DM(I2,M6) = F7
				toned{0}:
				DM(0x{3},I3) = F7""".format(side, EARLY + 8 * side, SIDE + 8 * side, 3 + side))
		self.add("""
			I3 = DM(0x1,I4)
			F11 = DM(0x2,I4)
			F2 = F11 + F11
			I0 = half
			F4 = DM(I0,M6)
			F5 = DM(I0,M6)
			F6 = DM(I0,M6)
			F7 = DM(I0,M6)
			F10 = DM(I0,M6)
			M0 = -0x3
			M1 = 0x5""")
		for side in "01":
			self.window("out" + side)
			self.ptr("I2", self.ring.read("out" + side, LATE + 5))
			self.add("""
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
				doubled{0}:""".format(side))

	def leave(self):
		"""
		Move the ring on by one block, restore the caller's registers and return.

		The last three instructions are how every compiled function in the synth returns.
		"""
		self.add("""
			R0 = DM(0x6,I4)
			I4 = R0
			R0 = DM(I4,M5)
			R1 = 0x8
			R0 = R0 + R1
			COMP(R0, R15)
			IF GE R0 = R0 - R15
			DM(I4,M5) = R0
			I12 = DM(M7,I6)""")
		for at, reg in enumerate(self.SAVED):
			self.add("%s = DM(-0x%x,I6)" % (reg, at + 2))
		self.add("JUMP (M14,I12) (DB)\nRFRAME\nNOP")


REVERB = 0x128264                       # stock reverb, audio routine
REVERB_OLD = (0x1607, 0xFFFF, 0xFFD2)   # its first instruction: reserve stack space
TONE_HANDLER = 0x12877E                 # stock tone knob handler, just after knob + modulation is stored
TONE_OLD = (0x0700, 0x0000, 0x0098)     # a conditional jump there
TONE_EXIT = 0x1287A9                    # the handler's own ending


def apply(program):
	"""
	Add the hall to a SharcProgram; returns its listing.

	The first instruction of the stock reverb jumps to ours. The stock tone handler returns as
	soon as it has added up knob and modulation, skipping the sines and the division of a filter
	that no longer runs.
	"""
	hall = Hall()
	program.replace_code(REVERB, REVERB_OLD, jump_words(REVERB, CODE_AT))
	program.replace_code(TONE_HANDLER, TONE_OLD, jump_words(TONE_HANDLER, TONE_EXIT))
	program.add_code(CODE_AT, hall.words)
	program.add_data(TABLES, hall.data)
	program.add_zeros(RAM, TABLES - RAM)
	return hall.listing
