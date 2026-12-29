#!/usr/bin/env python3
"""
test_params.py -- run the PIC32 side of a build in an emulator, without the synth.

Executes the firmware's own menu, knob, display and limit code from a .syx file and
compares it with the official firmware. Needs the `unicorn` package.

Usage: python test_params.py <build.syx> <official.syx>      stops with an error if anything is wrong
"""

import os
import struct
import sys

from unicorn import UC_ARCH_MIPS, UC_HOOK_CODE, UC_MODE_LITTLE_ENDIAN, UC_MODE_MIPS32, Uc
from unicorn.mips_const import (UC_CPU_MIPS32_74KF, UC_MIPS_REG_A0, UC_MIPS_REG_CP0_STATUS, UC_MIPS_REG_GP,
	UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_S0, UC_MIPS_REG_SP, UC_MIPS_REG_V0)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
from rev2fw import syx

FLASH, RAM, STOP = 0x9D000000, 0x80000000, 0x9D07FFF0
UI = 0x80014340                 # menu state; +0x2c = Misc Params position, +0x36 = layer
PARAMS = 0x8000236C             # edit buffer: u16 per parameter, layer B 0x800 bytes later
EVENT, TEXT, STACK = 0x80070000, 0x80070100, 0x80078000


class Synth:
	"""
	One firmware image with just enough around it to run its menu code.

	Calls that reach hardware or redraw the screen are recorded or skipped.
	"""

	def __init__(self, path):
		"""
		Load a .syx file and map flash and RAM.

		Status is set so use of the DSP instructions (lwx, lbux) does not trap.
		"""
		with open(path, "rb") as fh:
			image = syx.decode(fh.read())
		self.uc = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
		self.uc.ctl_set_cpu_model(UC_CPU_MIPS32_74KF)
		self.uc.mem_map(FLASH & 0x1FFFFFFF, 0x100000)
		self.uc.mem_write(FLASH & 0x1FFFFFFF, image)
		self.uc.mem_map(0, 0x80000)
		self.uc.mem_map(0x1F800000, 0x100000)
		self.uc.reg_write(UC_MIPS_REG_CP0_STATUS, 1 << 24 | 1 << 29)
		self.sent, self.drawn, self.skip = [], [], {}
		self.poke16(0x80006D10, 1)      # stock only forwards knob changes when this is set (Local Control)
		self.uc.hook_add(UC_HOOK_CODE, self.on_code)

	def on_code(self, uc, address, size, user):
		"""
		Replace the chosen functions: record their arguments and return at once.

		Everything not listed in self.skip runs for real.
		"""
		if address in self.skip:
			args = [uc.reg_read(UC_MIPS_REG_A0 + i) & 0xFFFFFFFF for i in range(4)]
			self.skip[address](args)
			uc.reg_write(UC_MIPS_REG_PC, uc.reg_read(UC_MIPS_REG_RA))

	def poke16(self, address, value):
		"""
		Write a halfword of RAM.

		Parameters and menu state are all halfwords.
		"""
		self.uc.mem_write(address & 0x1FFFFFFF, struct.pack("<H", value))

	def peek16(self, address):
		"""
		Read a halfword of RAM.

		See poke16.
		"""
		return struct.unpack("<H", self.uc.mem_read(address & 0x1FFFFFFF, 2))[0]

	def text(self, address):
		"""
		Read a zero-terminated string from RAM or flash.

		For whatever the firmware is about to draw.
		"""
		return bytes(self.uc.mem_read(address & 0x1FFFFFFF, 64)).split(b"\0")[0].decode("latin1")

	def call(self, address, *args, stack=(), stop=STOP):
		"""
		Call a firmware function; returns its result as a signed number.

		`stack` holds arguments beyond the fourth.
		"""
		uc = self.uc
		for i in range(32):
			uc.reg_write(UC_MIPS_REG_A0 - 4 + i, 0)
		for i, a in enumerate(args):
			uc.reg_write(UC_MIPS_REG_A0 + i, a & 0xFFFFFFFF)
		uc.mem_write((STACK + 16) & 0x1FFFFFFF, struct.pack("<%dI" % len(stack), *stack))
		uc.reg_write(UC_MIPS_REG_SP, STACK)
		uc.reg_write(UC_MIPS_REG_GP, 0x80010000)
		uc.reg_write(UC_MIPS_REG_RA, STOP)
		uc.emu_start(address, stop, count=2000000)
		assert uc.reg_read(UC_MIPS_REG_PC) & 0xFFFFFFFF == stop, "did not return: %x" % uc.reg_read(UC_MIPS_REG_PC)
		v = uc.reg_read(UC_MIPS_REG_V0) & 0xFFFFFFFF
		return v - (1 << 32) if v >> 31 else v

	def display(self, ident, value):
		"""
		The text shown for a parameter value.

		Runs the same function the menu page uses.
		"""
		self.call(0x9D0C05D0, ident, value, TEXT)
		return self.text(TEXT)

	def change(self, ident, value, movement, layer=0):
		"""
		Turn a knob: returns the stored value and what was sent to the SHARC.

		Uses the limit table exactly as the menu code does.
		"""
		where = PARAMS + 0x800 * layer + 2 * ident
		self.poke16(where, value)
		self.sent = []
		self.skip = {0x9D0DA644: lambda a: self.sent.append(a[0]), 0x9D0CB840: lambda a: None}
		maximum = struct.unpack("<H", self.uc.mem_read(0x1D0D69A4 + 4 * ident, 2))[0]
		self.call(0x9D0CC714, 0, layer, ident, movement, stack=(maximum,))
		self.skip = {}
		return self.peek16(where), self.sent

	def event(self, kind, movement):
		"""
		Send the Misc Params page a knob event: kind 10 = scroll, 11 = change value.

		The page's real event handler runs.
		"""
		self.uc.mem_write(EVENT & 0x1FFFFFFF, struct.pack("<HHBBHi", 0, 0, kind, 0, 0, movement))
		self.sent = []
		self.skip = {0x9D0DA644: lambda a: self.sent.append(a[0]), 0x9D0CB840: lambda a: None,
			0x9D0A2218: lambda a: None, 0x9D0B2B30: lambda a: None}
		self.uc.reg_write(UC_MIPS_REG_S0, 0)
		self.enter_handler()
		self.skip = {}

	def enter_handler(self):
		"""
		Run the handler from its first instruction with an event of the knob type.

		The type number is found by trying: only one leads to the knob code.
		"""
		if not hasattr(self, "knob_type"):
			table = struct.unpack("<19I", self.uc.mem_read(0x1D0A6DD0, 76))
			self.knob_type = table.index(0x9D0A6EC4)
		self.poke16(EVENT, self.knob_type)
		self.call(0x9D0A6D88, UI, EVENT)

	def page(self):
		"""
		The text lines the Misc Params page draws at the current position.

		Starts at the drawing code and stops before the screen is refreshed.
		"""
		self.drawn = []
		self.skip = {0x9D0B3140: lambda a: self.drawn.append(self.text(a[3])), 0x9D0CFE30: lambda a: None,
			0x9D0BF030: lambda a: None, 0x9D0D0260: lambda a: self.drawn.append(self.text(a[2]))}
		self.call(0x9D0B53B0, stop=0x9D0B5714)
		self.skip = {}
		return self.drawn


def main():
	"""
	Compare a build with the the official firmware and print what changed.

	Every parameter other than the intended ones must behave identically.
	"""
	new, old = Synth(sys.argv[1]), Synth(sys.argv[2])
	shape = range(204, 208)
	dests = (30, 65, 66, 67, 68, *range(93, 101), 102, 104, 106, 108, 110, 111, 112, 113, 114)

	print("--- Misc Params page, scrolling one click at a time")
	new.poke16(UI + 0x2C, 0)
	new.poke16(UI + 0x36, 0)
	for step in range(23):
		if step == 0 or step > 13:
			print("  position %2d: %s" % (new.peek16(UI + 0x2C), new.page()))
		new.event(10, 1)
	assert new.peek16(UI + 0x2C) == 20
	for synth in (old, new):
		synth.lines = []
		for position in range(17):
			synth.poke16(UI + 0x2C, position)
			synth.lines.append(list(synth.page()))
	print("  first 17 screens identical to the official firmware:", old.lines == new.lines)
	assert old.lines == new.lines

	print("--- turning the knob on LFO 1 Shape Mod, layer A then B")
	new.poke16(UI + 0x2C, 17)
	for layer in (0, 1):
		new.poke16(UI + 0x36, layer)
		where = PARAMS + 0x800 * layer + 2 * 204
		new.poke16(where, 0)
		for movement in (1, 1, -1, -1, -1, -200, -1, 500, 1):
			before = new.peek16(where)
			new.event(11, movement)
			stored = new.peek16(where)
			print("  %+4d -> stored %3d shows %-4s sent %s" % (
				movement, stored, new.page()[-1], [hex(x) for x in new.sent]))
			assert 1 <= stored <= 127 and new.sent == [(204 + 0x200 * layer) << 16 | stored] * (stored != before)

	print("--- all parameters")
	for ident in shape:
		assert [new.display(ident, v) for v in range(128)] == ["0"] + [str(v - 64) for v in range(1, 128)]
		for value in range(128):
			for movement in (-300, -5, -1, 1, 5, 300):
				want = max(1, min(127, (value or 64) + movement))
				assert new.change(ident, value, movement)[0] == want
	print("  Shape Mod display and knob rule: all 128 values x 6 movements correct on 4 parameters")
	different = set()
	for ident in range(233):
		if ident in shape or ident in dests:
			continue
		top = struct.unpack("<H", new.uc.mem_read(0x1D0D69A4 + 4 * ident, 2))[0]
		for value in {0, 1, 2, 29, 30, 52, 53, 54, 63, 64, top // 2, max(top - 1, 0), top}:
			if value > top:
				continue
			if new.display(ident, value) != old.display(ident, value):
				different.add(ident)
			for movement in (-300, -1, 1, 300):
				if new.change(ident, value, movement) != old.change(ident, value, movement):
					different.add(ident)
	print("  other parameters that behave differently from the official firmware:", sorted(different))
	assert not different

	print("--- destinations")
	for ident in dests:
		slew = ident in (112, 114)
		value, up = 0, [0]
		while len(up) < 80:
			value = new.change(ident, value, 1)[0]
			if value == up[-1]:
				break
			up.append(value)
		down = [value]
		while down[-1]:
			down.append(new.change(ident, down[-1], -1)[0])
		assert up == [v for v in range(58) if slew or v != 53] and down == up[::-1], (ident, up, down)
		assert all(new.display(ident, v) == old.display(ident, v) for v in range(54))
	print("  %d destination lists: 0-57 both ways; Seq Slew only on sequencer tracks 2 and 4" % len(dests))
	print("  end of list:", [new.display(65, v) for v in (51, 52, 54, 55, 56, 57)])

	print("--- loading a program: the limit check")
	for ident, value in [(204, 0), (205, 1), (206, 127), (207, 200), (65, 57), (93, 54), (68, 60), (22, 164)]:
		new.poke16(PARAMS + 2 * ident, value)
	new.call(0x9D0CAEB0)
	loaded = {i: new.peek16(PARAMS + 2 * i) for i in (204, 205, 206, 207, 65, 93, 68, 22)}
	print(" ", loaded)
	assert loaded == {204: 0, 205: 1, 206: 127, 207: 0, 65: 57, 93: 54, 68: 0, 22: 164}


if __name__ == "__main__":
	main()
