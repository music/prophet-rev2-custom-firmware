#!/usr/bin/env python3
"""
test_recall.py -- run Patch Recall in an emulator, through the firmware's own event handlers.

Loads a made-up program into the edit buffer, tweaks it, then sends the same button and MIDI
events the synth would. Judged on the edit buffer, on every message sent to the SHARC, and
against the same build without it for everything that should not have changed. Real knobs, screen, sound and
timing are NOT covered.

Usage: python test_recall.py <build.syx> <the same build made with --without recall>      exit status 0 = all correct
"""

import os
import random
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
from test_params import EVENT, PARAMS, UI, Synth

CLEAN, SWAP, SIZE = 0x8000336C, 0x8000494C, 0x1000
MAIN, HELD = 0x9D0ABCC4, 0x9D0A0850     # event handlers: normal, and while MISC PARAMS is down
SEND, WAIT, DRAW_EVENT = 0x9D0DA644, 0x9D0E74D8, 0x9D0B2B30
LIMITS, BPM, LIT, COMPARE, MISC = 0x9D0D69A4, 130, UI + 0x0E, 31, 32
VOICES = 0x80013FC8                     # one word per voice, cleared when notes are cut
FAILED = []


def check(ok, name):
	"""
	Print one result and remember failures.

	All checks run even after a failure.
	"""
	print("%s %s" % ("ok  " if ok else "FAIL", name))
	if not ok:
		FAILED.append(name)


class Rev2(Synth):
	"""
	The test_params.py synth plus button and CC events and whole-buffer access.

	Only the SHARC link, the waiting loop and the screen queue are stand-ins.
	"""

	def __init__(self, path):
		"""
		Read the limit table and settle on a legal starting state.

		Layer A is shown, stock main handler active.
		"""
		super().__init__(path)
		raw = self.uc.mem_read(LIMITS & 0x1FFFFFFF, 4 * 1024)
		self.limits = [struct.unpack_from("<HH", raw, 4 * i) for i in range(1024)]
		self.sent, self.waited, self.screens = [], [], 0

	def buffer(self, at, values=None):
		"""
		Read, or replace, one 2 x 1024 parameter copy.

		As a flat list: layer A, then layer B.
		"""
		if values is not None:
			self.uc.mem_write(at & 0x1FFFFFFF, struct.pack("<2048H", *values))
		return list(struct.unpack("<2048H", self.uc.mem_read(at & 0x1FFFFFFF, SIZE)))

	def handle(self, handler, kind, fields):
		"""
		Give one event to a handler, recording what goes to the SHARC.

		`fields` are the bytes after the event number and its spare halfword.
		"""
		self.uc.mem_write(EVENT & 0x1FFFFFFF, struct.pack("<HH", kind, 0) + fields + bytes(16))
		self.sent, self.waited, self.screens = [], [], 0
		self.skip = {SEND: lambda a: self.sent.append((a[0] >> 16, a[0] & 0xFFFF)),
			WAIT: lambda a: self.waited.append(a[0]), DRAW_EVENT: self.on_screen}
		result = self.call(handler, UI, EVENT)
		self.skip = {}
		return result

	def on_screen(self, args):
		"""
		Count screen redraw requests.

		The display itself is not emulated.
		"""
		self.screens += 1

	def button(self, handler, number, action=1):
		"""
		A button event: action 1 = press, 2 = release.

		Layout as read by both handlers: number at 4, action at 5.
		"""
		return self.handle(handler, 4, struct.pack("<BB", number, action))

	def cc(self, number, value):
		"""
		A Control Change event on channel 1.

		Layout: channel at 4, status at 5, number at 6, value at 8.
		"""
		return self.handle(MAIN, 11, struct.pack("<BBHH", 0, 0xB0, number, value))

	def load(self, program):
		"""
		Put a program where loading would: edit buffer and both copies.

		COMPARE off, sixteen voices marked as sounding.
		"""
		for at in (PARAMS, CLEAN, SWAP):
			self.buffer(at, program)
		self.poke16(LIT, 0)
		self.uc.mem_write(VOICES & 0x1FFFFFFF, struct.pack("<16I", *[60] * 16))

	def notes_held(self):
		"""
		True while no voice has been cut.

		Looks at the firmware's own voice table and at the messages it sent.
		"""
		table = struct.unpack("<16I", self.uc.mem_read(VOICES & 0x1FFFFFFF, 64))
		return table == (60,) * 16 and not any(0x439 <= ident < 0x449 for ident, _ in self.sent)


def make_program(synth, rng):
	"""
	A random legal program with arp, sequencer, unison and split off.

	Those act on notes when they change, so they get their own test.
	"""
	program = [rng.randint(0, synth.limits[i % 1024][0]) for i in range(2048)]
	for layer in (0, 1024):
		program[layer + BPM] = 100
		for ident in (123, 136, 231):
			program[layer + ident] = 0
	return program


def tweak(synth, rng, program, idents):
	"""
	Change the given parameters on both layers to other legal values.

	Returns the new buffer contents.
	"""
	out = list(program)
	for i in [layer + ident for layer in (0, 1024) for ident in idents]:
		top = synth.limits[i % 1024][0]
		out[i] = (program[i] + rng.randint(1, top)) % (top + 1)
	return out


def with_bpm(program, bpm):
	"""
	The program with both layers' BPM replaced.

	This is what a correct recall leaves behind.
	"""
	out = list(program)
	out[BPM] = out[1024 + BPM] = bpm
	return out


def main():
	"""
	Every trigger, every edge case, then a sweep over all buttons and CCs against the build without recall.

	Random programs with a fixed seed, so a failure can be repeated.
	"""
	new, old, rng = Rev2(sys.argv[1]), Rev2(sys.argv[2]), random.Random(1)
	quiet = [i for i in range(210) if i not in (69, 70, 71, 72, 123, 124, 130, 131, 133, 136)]
	combo = lambda: new.button(HELD, COMPARE)
	for name, trigger in (("MISC PARAMS + COMPARE", combo), ("CC 80 value 0", lambda: new.cc(80, 0)),
			("CC 80 value 127", lambda: new.cc(80, 127))):
		good = notes = exact = True
		for _ in range(20):
			program = make_program(new, rng)
			idents = rng.sample(quiet, 25)
			tweaked = with_bpm(tweak(new, rng, program, idents), 137)
			new.load(program)
			new.buffer(PARAMS, tweaked)
			good &= trigger() == 0 and new.buffer(PARAMS) == with_bpm(program, 137)
			good &= new.buffer(SWAP) == new.buffer(CLEAN) == program
			notes &= new.notes_held()
			want = {(i % 1024 + 0x200 * (i // 1024), program[i]) for i in range(2048)
				if tweaked[i] != program[i] and i % 1024 != BPM}
			got = [m for m in new.sent if m[0] < 0x400]
			exact &= set(got) == want and len(got) == len(want)
		check(good, name + ": saved values back on both layers, BPM kept")
		check(notes, name + ": no held note cut")
		check(exact, name + ": only the changed parameters sent, once each")

	program = make_program(new, rng)
	new.load(program)
	combo()
	check(not [m for m in new.sent if m[0] < 0x400] and new.notes_held() and new.buffer(PARAMS) == program,
		"nothing changed: nothing sent")

	tweaked = with_bpm(tweak(new, rng, program, [22, 40, 117, 300, 1000]), 137)
	new.load(program)
	new.buffer(PARAMS, tweaked)
	combo()
	check(new.buffer(PARAMS) == with_bpm(program, 137), "sequencer data comes back too")
	new.load(program)
	new.buffer(PARAMS, tweak(new, rng, program, [22]))
	combo()
	check(not any(m[0] in (115, 0x273) for m in new.sent), "FX type not re-sent when unchanged, so the tail survives")
	new.buffer(PARAMS, tweak(new, rng, program, [115, 118]))
	combo()
	check(new.waited.count(1500) == 4, "waits after FX parameters as stock does")

	# COMPARE lit, with the user's own BPM, and a knob turned while it was lit
	new.load(program)
	new.buffer(PARAMS, tweaked)
	new.button(MAIN, COMPARE)
	stock_cut = not new.notes_held()
	lit = new.peek16(LIT) == 1 and new.buffer(PARAMS) == program and new.buffer(SWAP) == tweaked
	new.poke16(PARAMS + 2 * 22, (program[22] + 1) % (new.limits[22][0] + 1))
	combo()
	check(lit and new.peek16(LIT) == 0 and new.buffer(PARAMS) == with_bpm(program, 137) and new.buffer(SWAP) == program,
		"COMPARE lit: turned off, saved patch back, own BPM kept, its copy clean")
	print("     (for reference, stock COMPARE cuts held notes: %s)" % stock_cut)
	new.button(MAIN, COMPARE)
	on = new.buffer(PARAMS) == program
	new.button(MAIN, COMPARE)
	check(on and new.peek16(LIT) == 0 and new.buffer(PARAMS) == with_bpm(program, 137), "COMPARE works normally afterwards")

	new.load(program)
	new.poke16(CLEAN + 2 * 22, new.limits[22][0] + 5)
	combo()
	check(new.peek16(PARAMS + 2 * 22) == new.limits[22][1], "illegal stored value becomes the default, as on load")

	# settings that act on notes themselves
	new.load(program)
	new.buffer(PARAMS, tweak(new, rng, program, [69, 70, 123, 124, 131, 133, 136, 231]))
	combo()
	check(new.buffer(PARAMS) == program, "arp, unison, A/B mode, clock divide come back")
	split = list(program)
	split[231] = 2
	new.load(split)
	new.buffer(PARAMS, tweak(new, rng, split, [22]))
	combo()
	check(new.notes_held(), "split mode: no held note cut")

	new.poke16(0x80006D10, 0)
	new.load(program)
	new.buffer(PARAMS, tweak(new, rng, program, [22]))
	combo()
	check((22, program[22]) in new.sent, "works with Local Control off")
	new.poke16(0x80006D10, 1)

	# the MISC PARAMS button around it
	new.load(program)
	new.uc.mem_write(UI & 0x1FFFFFFF, struct.pack("<I", HELD))
	new.poke16(UI + 0x20, 0)
	combo()
	drawn = new.screens
	new.button(HELD, COMPARE, 2)
	quiet_release = not new.sent
	new.button(HELD, MISC, 2)
	state = struct.unpack("<I", new.uc.mem_read(UI & 0x1FFFFFFF, 4))[0]
	check(drawn and quiet_release and state == MAIN, "screen redrawn; releasing both buttons returns to the normal screen")

	# everything else must behave as without recall
	odd, ram = [], lambda s: bytes(s.uc.mem_read(0, 0x70000))
	start = ram(new)
	cases = [(h, b, a) for h in (MAIN, HELD) for b in range(35 if h == MAIN else 33) for a in (1, 2, 3)]
	runs = [("button", c) for c in cases] + [("cc", (n, v)) for n in range(128) for v in (0, 64, 127)]
	skipped = 0
	for kind, args in runs:
		results = []
		for synth in (new, old):
			synth.uc.mem_write(0, start)
			synth.load(program)
			try:
				value = synth.button(*args) if kind == "button" else synth.cc(*args)
				results.append((value, synth.sent, synth.waited, synth.screens, ram(synth)))
			except Exception as error:
				results.append(type(error).__name__)
		skipped += isinstance(results[0], str) and results[0] == results[1]
		if results[0] != results[1]:
			odd.append((kind, args))
	expected = [("button", (HELD, COMPARE, 1))] + [("cc", (80, v)) for v in (0, 64, 127)]
	check(odd == expected, "%d button and CC events: only the two new triggers differ from a build without recall" % len(runs))
	if odd != expected:
		print("     ", odd[:20])
	print("     (%d of them could not be run in the emulator on either build)" % skipped)
	sys.exit(bool(FAILED))


if __name__ == "__main__":
	main()
