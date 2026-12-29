"""
patch_recall.py -- Patch Recall: put the saved program back for good, at once, while playing.

Two triggers: hold MISC PARAMS and press COMPARE, or send MIDI CC 80 with any value. Every
parameter of both layers returns to the program as it was loaded, except BPM. Only parameters
that differ are sent, so held notes and effect tails carry on where stock COMPARE cuts them.
If COMPARE is lit it is turned off first, as if it had never been pressed.

PIC32 only. Stock ignores both triggers, so two jump table entries are redirected and no
instruction is replaced.
"""

from .mips import (A0, A1, A2, A3, ADDIU, ADDU, BEQ, BNE, JR, LBU, LHU, LW, MOVN, RA, S0, S1, S2, S3, S4, SH, SLL, SLTIU, SLTU,
	SP, SW, T0, T1, T2, V0, V1, ZERO, Code, i_type, jump, load_address, r_type)

CC = 80                         # "general purpose button 1"; unused in stock
BPM = 130
FX_IDS = (115, 5)               # first FX parameter, count: stock waits longer after these
COMPARE = 31                    # button number

HELD_TABLE = 0x9D0A0908         # buttons pressed while MISC PARAMS is held
HELD_IGNORED = 0x9D0A1AE8       # stock entry: do nothing
HELD_RETURN = 0x9D0A1B08        # leave that handler with V1
CC_TABLE = 0x9D0B0888           # one entry per CC number
CC_OTHER = 0x9D0B0E58           # stock entry: look the CC up as a parameter (80 is none)
CC_RETURN = 0x9D0B1E88          # leave that handler with V1

LIVE = 0x8000236C               # edit buffer: 1024 u16 for layer A, then layer B
CLEAN = 0x8000336C              # copy made on program load, never edited
SWAP = 0x8000494C               # the copy COMPARE exchanges with the edit buffer
LAYER_BYTES, IDS = 0x800, 1024
LIMITS = 0x9D0D69A4             # u16 maximum, u16 default per parameter
LIT = 0x0E                      # menu state: COMPARE is lit
OTHER_BUTTON_USED = 0x20        # menu state: MISC PARAMS was a modifier, so do not open its page
WAKE_TIMER = 0x8001439C         # stock restarts this on MIDI parameter changes
WAKE_VALUE = 400000

SET_PARAM = 0x9D0CBD6C          # (1 = as from MIDI, layer, id, value)
WAIT = 0x9D0E74D8               # (microseconds, roughly)
SET_LED = 0x9D0E0B54            # (LED, state)
COMPARE_LED = 24
KNOB_PICKUP = 0x9D0D8098        # tell the knobs the stored values moved
COPY_NAME = 0x9D09F79C          # (menu state, layer)
REFRESH_LEDS = 0x9D0A2218       # (menu state)
DRAW = 0x9D09F774               # (menu state)


def frame(c, saved, enter):
	"""
	Append the code that saves or restores registers around a function.

	16 bytes stay free at the bottom, as the calling convention requires.
	"""
	size = 16 + 4 * len(saved) + 7 & ~7
	if enter:
		c.op(i_type(ADDIU, SP, SP, -size))
	c.op(*[i_type(SW if enter else LW, reg, SP, 16 + 4 * n) for n, reg in enumerate(saved)])
	if not enter:
		c.op(r_type(JR, 0, RA, 0), i_type(ADDIU, SP, SP, size))


def set_if_new():
	"""
	Function (layer, id, value): change one parameter, but only if it differs.

	The check cannot be left to the stock setter: called as from MIDI it never skips, and
	otherwise it silences all notes for Split Point before comparing. After each change it
	waits as long as stock does when it sends a program.
	"""
	c = Code()
	c.op(
		r_type(SLL, T0, 0, A0, 11),           # t0 = layer * 0x800
		r_type(SLL, T1, 0, A1, 1),            # t1 = id * 2
		r_type(ADDU, T0, T0, T1),
		*load_address(T1, LIVE),
		r_type(ADDU, T0, T0, T1),
		i_type(LHU, T0, T0, 0))
	c.branch(BNE, T0, A2, "change")
	c.op(0, r_type(JR, 0, RA, 0), 0)
	c.label("change")
	frame(c, (S0, RA), True)
	c.op(
		r_type(ADDU, S0, A1, ZERO),
		r_type(ADDU, A3, A2, ZERO),
		r_type(ADDU, A2, A1, ZERO),
		r_type(ADDU, A1, A0, ZERO))
	c.call(SET_PARAM, i_type(ADDIU, A0, ZERO, 1))
	c.op(i_type(ADDIU, T0, S0, -FX_IDS[0]), i_type(SLTIU, T0, T0, FX_IDS[1]))
	c.branch(BEQ, T0, ZERO, "wait")
	c.op(i_type(ADDIU, A0, ZERO, 5), i_type(ADDIU, A0, ZERO, 1500))
	c.label("wait")
	c.call(WAIT)
	frame(c, (S0, RA), False)
	return c.finish()


def recall(set_new):
	"""
	Function (menu state): the whole recall.

	A stored value above its maximum becomes the default, the rule stock applies on load.
	"""
	c, saved = Code(), (S0, S1, S2, S3, S4, RA)
	frame(c, saved, True)
	c.op(r_type(ADDU, S0, A0, ZERO), i_type(LHU, T0, S0, LIT))
	c.branch(BEQ, T0, ZERO, "copy")
	c.op(0)
	# COMPARE is lit: the user's own BPM is in the copy it swapped out
	for layer in (0, 1):
		c.op(*load_address(T0, SWAP + LAYER_BYTES * layer + 2 * BPM),
			i_type(LHU, A2, T0, 0), i_type(ADDIU, A0, ZERO, layer))
		c.call(set_new, i_type(ADDIU, A1, ZERO, BPM))
	c.op(i_type(SH, ZERO, S0, LIT))
	# COMPARE's copy goes back to clean too: turning knobs while it was lit had changed it
	c.label("copy")
	c.op(*load_address(T0, CLEAN), *load_address(T1, SWAP), i_type(ADDIU, T2, T0, 2 * LAYER_BYTES))
	c.label("copy_next")
	c.op(i_type(LW, V0, T0, 0), i_type(ADDIU, T0, T0, 4), i_type(SW, V0, T1, 0))
	c.branch(BNE, T0, T2, "copy_next")
	c.op(i_type(ADDIU, T1, T1, 4))
	# s1 = layer, s2 = id, s3 = where the clean value is, s4 = its limits
	c.op(*load_address(S3, CLEAN), i_type(ADDIU, S1, ZERO, 0))
	c.label("layer")
	c.op(i_type(ADDIU, S2, ZERO, 0), *load_address(S4, LIMITS))
	c.label("id")
	c.op(i_type(ADDIU, T0, ZERO, BPM))
	c.branch(BEQ, S2, T0, "next")
	c.op(
		i_type(LHU, A2, S3, 0),
		i_type(LHU, T0, S4, 0),
		i_type(LHU, T1, S4, 2),
		r_type(SLTU, T0, T0, A2),             # sltu: above the maximum?
		r_type(MOVN, A2, T1, T0),             # movn: then the default
		r_type(ADDU, A0, S1, ZERO))
	c.call(set_new, r_type(ADDU, A1, S2, ZERO))
	c.label("next")
	c.op(i_type(ADDIU, S2, S2, 1), i_type(ADDIU, S3, S3, 2), i_type(ADDIU, T0, ZERO, IDS))
	c.branch(BNE, S2, T0, "id")
	c.op(i_type(ADDIU, S4, S4, 4), i_type(ADDIU, S1, S1, 1), i_type(ADDIU, T0, ZERO, 2))
	c.branch(BNE, S1, T0, "layer")
	c.op(0, i_type(ADDIU, A0, ZERO, COMPARE_LED))
	c.call(SET_LED, i_type(ADDIU, A1, ZERO, 0))
	c.call(KNOB_PICKUP)
	for layer in (0, 1):
		c.op(r_type(ADDU, A0, S0, ZERO))
		c.call(COPY_NAME, i_type(ADDIU, A1, ZERO, layer))
	c.call(REFRESH_LEDS, r_type(ADDU, A0, S0, ZERO))
	c.call(DRAW, r_type(ADDU, A0, S0, ZERO))
	frame(c, saved, False)
	return c.finish()


def button_entry(recall_at):
	"""
	Table entry for COMPARE while MISC PARAMS is held. S1 = menu state, A1 = event.

	Acts on the press only, and marks MISC PARAMS as used so releasing it opens no page.
	"""
	c = Code()
	c.op(i_type(LBU, T0, A1, 5), i_type(ADDIU, T1, ZERO, 1))
	c.branch(BNE, T0, T1, "done")
	c.op(0, i_type(SH, T1, S1, OTHER_BUTTON_USED))
	c.call(recall_at, r_type(ADDU, A0, S1, ZERO))
	c.label("done")
	c.op(jump(HELD_RETURN), i_type(ADDIU, V1, ZERO, 0))
	return c.finish()


def cc_entry(recall_at):
	"""
	Table entry for the CC. S0 = menu state. The value is ignored.

	Restarts the wake timer first, as stock does for MIDI parameter changes.
	"""
	c = Code()
	c.op(*load_address(T0, WAKE_TIMER), *load_address(T1, WAKE_VALUE), i_type(SW, T1, T0, 0))
	c.call(recall_at, r_type(ADDU, A0, S0, ZERO))
	c.op(jump(CC_RETURN), i_type(ADDIU, V1, ZERO, 0))
	return c.finish()


def apply(image):
	"""
	Add Patch Recall to a mips.Image.

	New code first, then the two table entries that lead to it.
	"""
	image.start_section()
	set_new = image.add_words(set_if_new(), 16)
	recall_at = image.add_words(recall(set_new), 16)
	button = image.add_words(button_entry(recall_at), 16)
	cc = image.add_words(cc_entry(recall_at), 16)
	image.replace(HELD_TABLE + 4 * COMPARE, [HELD_IGNORED], [button])
	image.replace(CC_TABLE + 4 * CC, [CC_OTHER], [cc])
