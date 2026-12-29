#!/usr/bin/env python3
"""
test_din_channel.py -- run the firmware's own DIN MIDI parser and see which channels it accepts.

Exists because our first channel fix was only checked on the USB path, and the DIN parser's
own copy of the bug went unnoticed until someone plugged in a DIN controller. Bytes
are placed in the serial receive buffer as the interrupt would leave them, then the real
parser at 0x9d0d19a0 runs. Both the DIN and the USB channel tests are judged against the
MIDI rule itself: the global channel, plus the next one (16 wraps to 1) in Multi Mode.
The buttons, screen and voices behind the parser are NOT covered.

Usage: python test_din_channel.py <build.syx>      exit status 0 = all correct
"""

import os
import struct
import sys

from unicorn import UC_ARCH_MIPS, UC_HOOK_CODE, UC_MODE_LITTLE_ENDIAN, UC_MODE_MIPS32, Uc
from unicorn.mips_const import (UC_CPU_MIPS32_74KF, UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3,
	UC_MIPS_REG_CP0_STATUS, UC_MIPS_REG_GP, UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
from rev2fw import syx

FLASH = 0x1D000000
GP = 0x80010000
DIN_PARSER, USB_CHANNEL_TEST = 0x9D0D19A0, 0x9D0D14C4
GET_GLOBAL = 0x9D0CAF48
CHANNEL, MULTI_MODE = 2, 21             # global parameter numbers
RX_BUFFER, RX_READ, RX_WRITE = 0x8000AD8C, GP - 0x7EF4, GP - 0x7EF2
# Handlers shared by both ports: address -> (status byte, number of data bytes)
HANDLERS = {
	0x9D0D0B00: (0x80, 2), 0x9D0D0B60: (0x90, 2), 0x9D0D0BE0: (0xA0, 2), 0x9D0D0C40: (0xB0, 2),
	0x9D0D1604: (0xC0, 1), 0x9D0D0CC0: (0xD0, 1), 0x9D0D0D14: (0xE0, 2)}
SKIPPED = (0x9D0DBFE4, 0x9D0DBF5C, 0x9D0DC9AC, 0x9D0DC9BC, 0x9D0DC8B8, 0x9D0DC280)     # SysEx bookkeeping
STOP = 0x9D0FFFF0


class Port:
	"""
	The firmware with a fake global menu and recorders in place of the message handlers.

	Keeps the test to the one question that matters: which messages get through, and as what.
	"""

	def __init__(self, image):
		"""
		Map flash, RAM and the peripheral registers, and install the stand-ins.

		The peripherals read as zero, which means "nothing to send" to this code.
		"""
		self.settings, self.received = {}, []
		uc = self.uc = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
		uc.ctl_set_cpu_model(UC_CPU_MIPS32_74KF)
		uc.mem_map(FLASH, 0x100000)
		uc.mem_write(FLASH, image)
		uc.mem_map(0, 0x80000)
		uc.mem_map(0x1F800000, 0x100000)
		uc.reg_write(UC_MIPS_REG_CP0_STATUS, uc.reg_read(UC_MIPS_REG_CP0_STATUS) | 1 << 24)
		for address in (GET_GLOBAL, *HANDLERS, *SKIPPED):
			uc.hook_add(UC_HOOK_CODE, self.on_call, begin=address, end=address)

	def on_call(self, uc, address, size, user):
		"""
		Answer a settings lookup or record a delivered message, then return at once.

		Program Change and channel pressure carry one data byte, so the rest is ignored.
		"""
		value = 0
		if address == GET_GLOBAL:
			value = self.settings.get(uc.reg_read(UC_MIPS_REG_A0), 0)
		elif address in HANDLERS:
			status, count = HANDLERS[address]
			data = [uc.reg_read(r) & 0xFF for r in (UC_MIPS_REG_A2, UC_MIPS_REG_A3)][:count]
			self.received.append((status | uc.reg_read(UC_MIPS_REG_A1), *data))
		uc.reg_write(UC_MIPS_REG_V0, value)
		uc.reg_write(UC_MIPS_REG_PC, uc.reg_read(UC_MIPS_REG_RA))

	def call(self, address, a0=0):
		"""
		Run one firmware function to its return; gives back its result.

		The instruction limit turns an endless loop into a visible failure.
		"""
		uc = self.uc
		uc.reg_write(UC_MIPS_REG_SP, 0x80078000)
		uc.reg_write(UC_MIPS_REG_GP, GP)
		uc.reg_write(UC_MIPS_REG_RA, STOP)
		uc.reg_write(UC_MIPS_REG_A0, a0)
		uc.emu_start(address, STOP, count=200000)
		assert uc.reg_read(UC_MIPS_REG_PC) & 0xFFFFFFFF == STOP
		return uc.reg_read(UC_MIPS_REG_V0)

	def din(self, data):
		"""
		Receive bytes on the DIN port; returns the messages the synth acted on.

		The parser handles one message per call, so it is called until the buffer is empty.
		"""
		self.uc.mem_write(RX_BUFFER & 0x7FFFFF, bytes(data))
		self.uc.mem_write(RX_READ & 0x7FFFFF, struct.pack("<HH", 0, len(data)))
		self.received = []
		for _ in range(len(data) + 1):
			self.call(DIN_PARSER)
		assert struct.unpack("<HH", self.uc.mem_read(RX_READ & 0x7FFFFF, 4)) == (len(data), len(data))
		return self.received


def expected_channels(channel, multi):
	"""
	The channels (0-15) that should be heard; a global channel of 0 means All.

	This is the MIDI rule written out, not a copy of the firmware's arithmetic.
	"""
	if channel == 0:
		return set(range(16))
	return {channel - 1} | ({0 if channel == 16 else channel} if multi else set())


def main():
	"""
	Try every global channel, with Multi Mode off and on, against every incoming channel.

	Each incoming channel gets one of each message type, plus a second note without its
	status byte (running status), which many hardware controllers send.
	"""
	with open(sys.argv[1], "rb") as fh:
		image = syx.decode(fh.read())
	port, bad = Port(image), {"DIN": [], "USB": []}
	for multi in (0, 1):
		for channel in range(17):
			port.settings = {CHANNEL: channel, MULTI_MODE: multi}
			want = expected_channels(channel, multi)
			sent, usb = [], set()
			for c in range(16):
				sent += [(0x90 | c, 60, 100), (0x90 | c, 64, 90), (0x80 | c, 60, 10), (0xA0 | c, 60, 5), (0xB0 | c, 74, 33),
					(0xC0 | c, 7), (0xD0 | c, 44), (0xE0 | c, 1, 65)]
				if port.call(USB_CHANNEL_TEST, c):
					usb.add(c)
			data = [b for i, m in enumerate(sent) for b in (m[1:] if i % 8 == 1 else m)]
			got = port.din(data)
			if got != [m for m in sent if m[0] & 15 in want]:
				bad["DIN"].append((channel, multi, sorted({m[0] % 16 + 1 for m in got} - {channel})))
			if usb != want:
				bad["USB"].append((channel, multi, sorted({c + 1 for c in usb} - {channel})))
	for name, cases in bad.items():
		print("%-4s %s: %d of 34 settings wrong" % ("FAIL" if cases else "ok", name, len(cases)))
		for channel, multi, heard in cases:
			print("       global channel %d, Multi Mode %s: layer B heard on %s" % (channel, "on" if multi else "off", heard))
	return 1 if any(bad.values()) else 0


if __name__ == "__main__":
	sys.exit(main())
