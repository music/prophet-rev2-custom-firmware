"""
program_number.py -- keeps the bank and program number at the top of the screen right in Multi Mode.

In Multi Mode a MIDI program change loads one layer. Stock shows the new name but never
stores the new number, so the screen keeps the old one, and so does everything that starts
from it: the Write page and stepping through programs. Here each layer remembers what was
loaded into it, and the screen shows the number of the layer being viewed, as it already
does with the name.

PIC32 only. Three calls are redirected. With Multi Mode off, the screen works as in stock.
"""

from .layout import LAYER_NUMBERS, LAYER_NUMBERS_END
from .mips import (A0, A1, A3, ADDIU, ADDU, BEQ, JR, LHU, LW, RA, S0, S1, SH, SLL, SLTIU, SP, SW, T0, T1, V0, ZERO, Code,
	i_type, jump, load_address, r_type)

LOAD_LAYER = 0x9D0C453C         # (bank, program, from layer, to layer)
LOAD_LAYER_CALL = 0x9D0A6CD8    # its only call. S1 = menu state
LOAD_BOTH = 0x9D0C4B00          # (bank, program)
LOAD_BOTH_CALL = 0x9D0A7ADC     # in the loader used by the panel, by MIDI with Multi Mode off, and at power-on
DRAW = 0x9D09F774               # (menu state)
DRAW_CALL = 0x9D0A4D5C          # end of "view layer A, B or both", 0x9d0a4ad4. S0 = menu state

GET_GLOBAL = 0x9D0CAF48         # (setting number)
MULTI_MODE = 21
VIEW = 0x36                     # menu state: 0 = layer A, 1 = layer B, 2 = both
BANK, PROGRAM = 0x38, 0x3A      # menu state: the numbers on the screen

# Start-up clears each variable listed in a table. This is the length of the last one in RAM,
# so a larger value clears the memory after it too, which is where LAYER_NUMBERS is.
CLEARED_LENGTH = 0x9D0DEFEC
LAST_VARIABLE, LAST_LENGTH = 0x80014D78, 12


def show_viewed():
	"""
	Function (menu state): put the viewed layer's numbers on the screen, if in Multi Mode.

	Viewing both layers counts as layer A, whose name is the one shown.
	"""
	c = Code()
	c.op(i_type(ADDIU, SP, SP, -24), i_type(SW, RA, SP, 20), i_type(SW, S0, SP, 16), r_type(ADDU, S0, A0, ZERO))
	c.call(GET_GLOBAL, i_type(ADDIU, A0, ZERO, MULTI_MODE))
	c.branch(BEQ, V0, ZERO, "done")
	c.op(i_type(LHU, T0, S0, VIEW), i_type(ADDIU, T1, ZERO, 1))
	c.branch(BEQ, T0, T1, "layer")
	c.op(0, r_type(ADDU, T0, ZERO, ZERO))
	c.label("layer")
	c.op(
		r_type(SLL, T0, 0, T0, 2),
		*load_address(T1, LAYER_NUMBERS),
		r_type(ADDU, T1, T1, T0),
		i_type(LHU, T0, T1, 0),
		i_type(SH, T0, S0, BANK),
		i_type(LHU, T0, T1, 2),
		i_type(SH, T0, S0, PROGRAM))
	c.label("done")
	c.op(i_type(LW, S0, SP, 16), i_type(LW, RA, SP, 20), r_type(JR, 0, RA, 0), i_type(ADDIU, SP, SP, 24))
	return c.finish()


def load_layer(show):
	"""
	Replaces the call that loads one layer: remember its numbers, load, update the screen's.

	Sits after the stock range checks, so only programs that really load are remembered.
	"""
	c = Code()
	c.op(i_type(ADDIU, SP, SP, -24), i_type(SW, RA, SP, 20), i_type(SLTIU, T0, A3, 2))
	c.branch(BEQ, T0, ZERO, "load")
	c.op(
		r_type(SLL, T0, 0, A3, 2),
		*load_address(T1, LAYER_NUMBERS),
		r_type(ADDU, T1, T1, T0),
		i_type(SH, A0, T1, 0),
		i_type(SH, A1, T1, 2))
	c.label("load")
	c.call(LOAD_LAYER)
	c.call(show, r_type(ADDU, A0, S1, ZERO))
	c.op(i_type(LW, RA, SP, 20), r_type(JR, 0, RA, 0), i_type(ADDIU, SP, SP, 24))
	return c.finish()


def load_both():
	"""
	Replaces the call that loads a whole program: both layers now have the same numbers.

	Stock stores the ones on the screen itself here. Continues in the stock loader.
	"""
	c = Code()
	c.op(*load_address(T1, LAYER_NUMBERS))
	for layer in (0, 4):
		c.op(i_type(SH, A0, T1, layer), i_type(SH, A1, T1, layer + 2))
	c.op(jump(LOAD_BOTH), 0)
	return c.finish()


def draw(show):
	"""
	Replaces the redraw after the viewed layer changed: update the numbers first.

	All switches between layers end here, whatever caused them.
	"""
	c = Code()
	c.op(i_type(ADDIU, SP, SP, -24), i_type(SW, RA, SP, 20))
	c.call(show)
	c.op(i_type(LW, RA, SP, 20), i_type(ADDIU, SP, SP, 24), jump(DRAW), r_type(ADDU, A0, S0, ZERO))
	return c.finish()


def apply(image):
	"""
	Add the feature to a mips.Image.

	New code first, then the three calls, then the memory it needs.
	"""
	assert LAST_VARIABLE + LAST_LENGTH == LAYER_NUMBERS
	image.start_section()
	show = image.add_words(show_viewed(), 16)
	for at, old, code in ((LOAD_LAYER_CALL, LOAD_LAYER, load_layer(show)), (LOAD_BOTH_CALL, LOAD_BOTH, load_both()),
			(DRAW_CALL, DRAW, draw(show))):
		image.replace(at, [jump(old, link=True)], [jump(image.add_words(code, 16), link=True)])
	image.replace(CLEARED_LENGTH - 4, [LAST_VARIABLE, LAST_LENGTH], [LAST_VARIABLE, LAYER_NUMBERS_END - LAST_VARIABLE])
