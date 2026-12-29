"""
osc_slop.py -- Osc Slop also moves the filter and the envelopes.

Stock gives every oscillator of every voice its own slow random drift. The Slop knob, its
modulation and the detuning stay exactly as they are. This adds one SHARC routine that copies
each voice's oscillator 1 drift, scaled by the same slop amount, into that voice's modulation
of cutoff and of filter/amp attack, decay and release.
"""

from .layout import SLOP_CODE
from .sharc_opcodes import LT, Asm, jump_words

# How far things move per semitone of drift, at full Slop. Drift never exceeds 4 semitones.
CUTOFF_STEPS = 4.0              # cutoff knob steps
ENVELOPE_STEPS = 3.0            # attack/decay/release knob steps

CUTOFF_STEP = 205 / 32768       # one cutoff knob step as a modulation value (default calibration)
ENVELOPE_STEP = 1 / 128         # one envelope time step as a modulation value
CUTOFF = 10                     # destination numbers
ENVELOPES = (29, 30, 33, 34, 37, 38)    # filter and amp attack, decay, release
SLOP = 49

HOOK = 0x126D8C                 # just after the modulation values are cleared for a new tick
HOOK_OLD = (0x0F15, 0x000B, 0x623C)     # I5 = 0xb623c, repeated at the end of our routine
RETURN_TO = HOOK + 3
WRITE_TABLE, READ_TABLE = 0xB3684, 0xB3694      # per voice: values being built, values in use
LAYER_MAP, LAYER_MODE = 0xB4452, 0xB2EE1        # voice-to-layer list and which list is active
KNOB, DRIFT = 0xB2ECE, 0xB2EAC  # squared Slop knob per layer; drift, voice * 2 + oscillator
SLOP_LIMIT = 0x3F7FBE77         # 0.999, the limit stock uses for the detuning


def make_code():
	"""
	Assemble the routine; returns its 16-bit words.

	Uses only registers the compiled code lets any called function destroy. The code
	after the hook can call a function, so none of them can hold anything there. The
	values are stored rather than added because the hook runs right after they are cleared.
	"""
	c = Asm(SLOP_CODE)
	c.two("xor", 12, 12)                    # R12 = voice
	c.label("voice")
	c.offset(12)
	c.index(READ_TABLE)
	c.lookup(c.I4)
	c.load(8, SLOP)                         # F8 = modulation of Slop, as the detuning reads it
	c.op(0x1002, LAYER_MODE >> 16, LAYER_MODE & 0xFFFF)     # R2 = DM(LAYER_MODE)
	c.two("add", 2, 12)
	c.offset(2)
	c.index(LAYER_MAP)
	c.lookup(1)                             # R1 = this voice's layer
	c.offset(1)
	c.index(KNOB)
	c.lookup(0)
	c.two("fadd", 8, 0)
	c.imm(0, SLOP_LIMIT)
	c.clip(8, 0)                            # F8 = slop amount, same formula as the detuning
	c.two("pass", 2, 12)
	c.two("add", 2, 2)
	c.offset(2)
	c.index(DRIFT)
	c.lookup(1)
	c.two("fmul", 8, 1)                     # F8 = oscillator 1 drift in semitones
	c.offset(12)
	c.index(WRITE_TABLE)
	c.lookup(c.I4)
	c.fimm(2, CUTOFF_STEPS * CUTOFF_STEP)
	c.two("fmul", 2, 8)
	c.store(CUTOFF, 2)
	c.fimm(2, ENVELOPE_STEPS * ENVELOPE_STEP)
	c.two("fmul", 2, 8)
	for destination in ENVELOPES:
		c.store(destination, 2)
	c.op(0xC5CC)                            # R12 = R12 + 1
	c.imm(1, 16)
	c.two("comp", 12, 1)
	c.jump("voice", LT)
	c.imm(2, 0)                             # what the two instructions before the hook had set
	c.imm(1, 16)
	c.op(*HOOK_OLD)
	c.jump(RETURN_TO)
	return c.finish()


def apply(program):
	"""
	Add the routine to a SharcProgram and divert the hook to it.

	The hook runs once per control tick, 2756 times a second.
	"""
	program.replace_code(HOOK, HOOK_OLD, jump_words(HOOK, SLOP_CODE))
	program.add_code(SLOP_CODE, make_code())
