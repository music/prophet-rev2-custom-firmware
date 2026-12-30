#!/usr/bin/env python3
"""
test_program_number.py -- check the "U3 P1" at the top of the screen, in an emulator.

Sends MIDI bytes and button presses through the firmware's own code and reads the text it
would draw. Judged against a simple rule: in Multi Mode the screen shows what was last loaded
into the layer being viewed. With Multi Mode off, all of RAM must match a build without the
feature. Reading programs from their chip, the display itself and timing are NOT covered.

Usage: python test_program_number.py <build.syx> <the same build made with --without number>      exit status 0 = all correct
"""

import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
from rev2fw.layout import LAYER_NUMBERS, LAYER_NUMBERS_END
from test_recall import DRAW_EVENT, FAILED, MAIN, SEND, WAIT, Rev2, check
from test_params import EVENT, PARAMS, UI

LOAD_LAYER, LOAD_BOTH = 0x9D0C453C, 0x9D0C4B00  # these read the program chip
LOADER, LAYER_LOADER = 0x9D0A7A20, 0x9D0A6BFC
POST, WAIT_MS = 0x9D0E530C, 0x9D0E750C
DIN_PARSER, RX_BUFFER, RX_READ = 0x9D0D19A0, 0x8000AD8C, 0x80010000 - 0x7EF4
DRAW_NUMBERS, SET_FONT, DRAW_TEXT = 0x9D0B23C0, 0x9D0CFE30, 0x9D0D0260
CLEAR_VARIABLES = 0x9D0E7298
GLOBALS, CHANNEL, PARAM_RECEIVE, MIDI_CONTROL, MULTI_MODE, PROGRAM_CHANGE = 0x80006CF8, 2, 6, 7, 21, 22
VIEW, BANK, PROGRAM = UI + 0x36, UI + 0x38, UI + 0x3A
EDIT_LAYER_B = 26
STACKED = 231                           # parameter: 0 = one layer, 1 = stack, 2 = split


class Screen(Rev2):
	"""
	The test_recall.py synth plus MIDI bytes, program loading and the top line of the screen.

	The two functions that read the program chip only record what they were asked for.
	"""

	def __init__(self, path, multi):
		"""
		Listen on channel 1 (and 2 in Multi Mode), then load program U1 P1 as power-on does.

		Starts with rubbish in the new variables, so that relying on it would show.
		"""
		super().__init__(path)
		self.loads, self.posted = [], []
		self.uc.mem_write(LAYER_NUMBERS & 0x1FFFFFFF, b"\xa5" * 8)
		for number, value in ((CHANNEL, 1), (PARAM_RECEIVE, 1), (MIDI_CONTROL, 1), (PROGRAM_CHANGE, 1),
				(MULTI_MODE, multi), (12, 1)):
			self.poke16(GLOBALS + 2 * number, value)
		self.run(LOADER, UI, 0, 0, 1)

	def run(self, address, *args, stack=()):
		"""
		Call a firmware function with everything that needs hardware replaced.

		Returns nothing: the results are in RAM and in self.loads.
		"""
		ignore = lambda a: None
		self.skip = {SEND: ignore, WAIT: ignore, WAIT_MS: ignore, DRAW_EVENT: self.on_screen,
			LOAD_BOTH: lambda a: self.loads.append((a[0], a[1], "both")),
			LOAD_LAYER: lambda a: self.loads.append((a[0], a[1], a[3])),
			POST: lambda a: self.posted.append(bytes(self.uc.mem_read(a[1] & 0x1FFFFFFF, 16)))}
		self.call(address, *args, stack=stack)
		self.skip = {}

	def midi(self, *data):
		"""
		Receive bytes on the DIN port and handle the events that come out.

		The parser takes one message per call; its event is handled before the next one.
		"""
		self.uc.mem_write(RX_BUFFER & 0x1FFFFFFF, bytes(data))
		self.uc.mem_write(RX_READ & 0x1FFFFFFF, struct.pack("<HH", 0, len(data)))
		for _ in range(len(data) + 1):
			self.posted = []
			self.run(DIN_PARSER)
			for event in self.posted:
				self.uc.mem_write(EVENT & 0x1FFFFFFF, struct.pack("<H", 11) + event[2:])
				self.run(MAIN, UI, EVENT)

	def press(self, number, action=1):
		"""
		A button event for the normal screen: action 1 = press, 3 = hold.

		Same layout as in test_recall.py.
		"""
		self.uc.mem_write(EVENT & 0x1FFFFFFF, struct.pack("<HHBB", 4, 0, number, action) + bytes(16))
		self.run(MAIN, UI, EVENT)

	def shown(self):
		"""
		The two texts at the top left, such as ("U3", "P1").

		Drawn by the real code; only the font and the pixels are left out.
		"""
		texts = []
		self.skip = {SET_FONT: lambda a: None, DRAW_TEXT: lambda a: texts.append(self.text(a[2]))}
		self.call(DRAW_NUMBERS)
		self.skip = {}
		return tuple(t.replace(" ", "") for t in texts)


def label(bank, program):
	"""
	What the screen should say for a bank 0-7 and program 0-127.

	Banks 0-3 are the user banks, 4-7 the factory banks.
	"""
	return "%s%d" % ("UF"[bank // 4], bank % 4 + 1), "P%d" % (program + 1)


def main():
	"""
	The reported case, the rules one by one, a long random session, then Multi Mode off.

	The random session compares the screen after every step with a few lines of Python.
	"""
	new_path, old_path = sys.argv[1:3]
	old = Screen(old_path, 1)
	old.midi(0xB0, 32, 2, 0xC0, 1)
	check(old.loads[-1] == (2, 1, 0) and old.shown() == label(0, 0), "without the feature: U3 P2 loads, screen stays on U1 P1 (the bug)")

	s = Screen(new_path, 1)
	check(s.shown() == label(0, 0), "power-on: first program shown")
	s.midi(0xB0, 32, 2, 0xC0, 1)
	check(s.loads[-1] == (2, 1, 0) and s.shown() == label(2, 1), "bank 3 and program 2 on layer A's channel: screen shows U3 P2")
	s.midi(0xC1, 9)
	check(s.loads[-1] == (2, 9, 1) and s.shown() == label(2, 1), "program 10 on layer B's channel while viewing A: loads, screen stays")
	s.press(EDIT_LAYER_B)
	check(s.peek16(VIEW) == 1 and s.shown() == label(2, 9), "Edit Layer B: screen shows layer B's U3 P10")
	s.midi(0xC1, 10)
	check(s.shown() == label(2, 10), "layer B changes while viewed: screen follows")
	s.midi(0xC0, 5)
	check(s.shown() == label(2, 10), "layer A changes while viewing B: screen stays")
	s.press(EDIT_LAYER_B)
	check(s.peek16(VIEW) == 0 and s.shown() == label(2, 5), "back to layer A: its latest program")
	s.poke16(PARAMS + 2 * STACKED, 1)       # viewing both is only possible with stacked or split layers
	s.press(EDIT_LAYER_B, 3)
	check(s.peek16(VIEW) == 2 and s.shown() == label(2, 5), "viewing both layers: layer A's program")
	s.midi(0xC1, 7)
	check(s.loads[-1] == (2, 7, 1) and s.shown() == label(2, 5), "layer B changes while viewing both: screen stays")
	s.poke16(PARAMS + 2 * STACKED, 0)
	s.run(LOADER, UI, 6, 99, 0)
	first = s.shown()
	assert s.peek16(VIEW) == 0
	s.press(EDIT_LAYER_B)
	check(first == s.shown() == label(6, 99), "program chosen on the panel: both layers show F3 P100")
	count = len(s.loads)
	for bank, program in ((8, 0), (0, 129)):
		s.run(LAYER_LOADER, UI, bank, program, 1, stack=(1, 1))
	check(len(s.loads) == count and s.shown() == label(6, 99), "impossible numbers: nothing loaded, nothing remembered")

	rng, good = random.Random(1), True
	s = Screen(new_path, 1)
	layers, bank = [(0, 0), (0, 0)], 0
	s.poke16(PARAMS + 2 * STACKED, 1)
	for step in range(600):
		kind = rng.choice(("bank", "midi", "midi", "midi", "view", "both", "panel"))
		view = s.peek16(VIEW)
		if kind == "bank":
			bank = rng.randrange(8)
			s.midi(0xB0, 32, bank)
		elif kind == "midi":
			layer, program = rng.randrange(2), rng.randrange(128)
			s.midi(0xC0 + layer, program)
			layers[layer] = bank, program
		elif kind == "panel":
			program = rng.randrange(8), rng.randrange(128)
			s.run(LOADER, UI, *program, 0)
			layers = [program, program]
		else:
			s.press(EDIT_LAYER_B, 1 if kind == "view" else 3)
			good &= s.peek16(VIEW) == (2 if kind == "both" else 1 if view == 0 else 0)
		want = layers[1 if s.peek16(VIEW) == 1 else 0]
		good &= s.shown() == label(*want) and (s.peek16(BANK), s.peek16(PROGRAM)) == want
	check(good, "600 random steps: screen and stored numbers right after each one")

	# Multi Mode off: nothing but the new variables may differ, whatever happens
	same, midi_loads = True, 0
	pair = [Screen(p, 0) for p in (new_path, old_path)]
	for step in range(300):
		kind, a, b = rng.randrange(6), rng.randrange(8), rng.randrange(128)
		stacked = rng.randrange(3)
		rams, before = [], len(pair[0].loads)
		for synth in pair:
			synth.poke16(PARAMS + 2 * STACKED, stacked)
			if kind == 0:
				synth.midi(0xB0, 32, a)
			elif kind == 1:
				synth.midi(0xC0, b)
			elif kind in (2, 3):
				synth.press(EDIT_LAYER_B, 1 if kind == 2 else 3)
			elif kind == 4:
				synth.run(LOADER, UI, a, b, 0)
			else:
				synth.run(LAYER_LOADER, UI, a, b, 0, stack=(b & 1, 0))
			ram = bytearray(synth.uc.mem_read(0, 0x70000))
			ram[LAYER_NUMBERS & 0x1FFFFFFF:LAYER_NUMBERS_END & 0x1FFFFFFF] = bytes(8)
			rams.append((bytes(ram), synth.shown(), synth.loads[-1], synth.screens))
		same &= rams[0] == rams[1]
		midi_loads += kind < 2 and len(pair[0].loads) > before
	check(same and midi_loads > 50, "Multi Mode off, 300 random steps: RAM, screen and loads identical to a build without the feature")

	# start-up clears the new variables and leaves the rest as it was
	rams = []
	for synth in pair:
		synth.uc.mem_write(0, b"\xa5" * 0x70000)
		synth.call(CLEAR_VARIABLES)
		rams.append(bytes(synth.uc.mem_read(0, 0x70000)))
	at, end = LAYER_NUMBERS & 0x1FFFFFFF, LAYER_NUMBERS_END & 0x1FFFFFFF
	check(rams[0][at:end] == bytes(8) and rams[1][at:end] == b"\xa5" * 8 and rams[0][:at] == rams[1][:at] and rams[0][end:] == rams[1][end:],
		"start-up: only the 8 new bytes are cleared in addition")
	sys.exit(bool(FAILED))


if __name__ == "__main__":
	main()
