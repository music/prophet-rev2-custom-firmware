#!/usr/bin/env python3
"""
test_boot.py -- run the firmware's own FPGA and SHARC loaders in an emulator.

Exists because one of our builds passed every other check and still left the synth dead:
its tables overwrote part of the FPGA image, and the loader retries forever. This runs the real start-up code from 0x9d0be1d8 and checks what each chip
is sent. The FPGA is modelled as "reports success only for an unmodified image B",
which is what our synth (with an XC6SLX4) uses; the rest of the start-up is NOT covered.

Usage: python test_boot.py <build.syx> <official.syx>      exit status 0 = both chips load
"""

import os
import struct
import sys

from unicorn import (UC_ARCH_MIPS, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MODE_LITTLE_ENDIAN,
	UC_MODE_MIPS32, Uc)
from unicorn.mips_const import (UC_CPU_MIPS32_74KF, UC_MIPS_REG_A0, UC_MIPS_REG_CP0_STATUS, UC_MIPS_REG_GP,
	UC_MIPS_REG_PC, UC_MIPS_REG_RA, UC_MIPS_REG_SP, UC_MIPS_REG_V0)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
from rev2fw import stock, syx

FLASH = 0x1D000000
START, END = 0x9D0BE1D8, 0x9D0BE1E8     # FPGA load, then SHARC load
SEND_BYTE, SEND_IMAGE = 0x9D0E566C, 0x9D0E56D4
PICK_IMAGE, SAVE_CHOICE = 0x9D0C4E6C, 0x9D0C5478
DELAYS = (0x9D0E750C, 0x9D0E74D8)
IMAGE_B = (0x4BF74, 0x8C8CC)
PORTF, SHARC_READY = 0x1F860520, 0x1F860120
SPI1_STATUS, SPI1_DATA = 0x1F821010, 0x1F821020
MAX_ATTEMPTS = 4


class Board:
	"""
	The firmware plus just enough fake hardware to run its two chip loaders.

	Records what each chip would receive so it can be compared with what was intended.
	"""

	def __init__(self, image, good_fpga):
		"""
		Map flash, RAM and the peripheral registers, and install the stand-ins.

		good_fpga is the only byte stream the modelled FPGA accepts.
		"""
		self.good_fpga, self.attempts, self.sharc = good_fpga, [], []
		self.uc = uc = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_LITTLE_ENDIAN)
		uc.ctl_set_cpu_model(UC_CPU_MIPS32_74KF)
		uc.mem_map(FLASH, 0x100000)
		uc.mem_write(FLASH, image)
		uc.mem_map(0, 0x80000)
		uc.mem_map(0x1F800000, 0x100000)
		uc.reg_write(UC_MIPS_REG_CP0_STATUS, 1 << 24 | 1 << 29)
		for address in (SEND_BYTE, SEND_IMAGE, PICK_IMAGE, SAVE_CHOICE, *DELAYS):
			uc.hook_add(UC_HOOK_CODE, self.on_code, begin=address, end=address)
		uc.hook_add(UC_HOOK_MEM_READ, self.on_read, begin=0x1F800000, end=0x1F8FFFFF)
		uc.hook_add(UC_HOOK_MEM_WRITE, self.on_write, begin=0x1F800000, end=0x1F8FFFFF)

	def leave(self, value=0):
		"""
		Return from the current firmware function at once.

		Used for delays and for calls that reach other hardware.
		"""
		self.uc.reg_write(UC_MIPS_REG_V0, value)
		self.uc.reg_write(UC_MIPS_REG_PC, self.uc.reg_read(UC_MIPS_REG_RA))

	def on_code(self, uc, address, size, user):
		"""
		Collect FPGA bytes and skip waiting.

		Gives up after MAX_ATTEMPTS FPGA loads, because the real code never would.
		"""
		if address == SEND_IMAGE:
			if len(self.attempts) == MAX_ATTEMPTS:
				uc.emu_stop()
			else:
				self.attempts.append(bytearray())
		elif address == SEND_BYTE:
			self.attempts[-1].append(uc.reg_read(UC_MIPS_REG_A0) & 0xFF)
			self.leave()
		else:
			self.leave(1 if address == PICK_IMAGE else 0)

	def on_read(self, uc, access, address, size, value, user):
		"""
		Supply the status bits the loaders wait for.

		The FPGA's "done" bit depends on what it was sent.
		"""
		if address == PORTF:
			done = bool(self.attempts) and self.attempts[-1] == self.good_fpga
			uc.mem_write(address, struct.pack("<I", 2 if done else 0))
		elif address == SPI1_STATUS:
			uc.mem_write(address, struct.pack("<I", 1))
		elif address == SHARC_READY:
			uc.mem_write(address, struct.pack("<I", 0x100))

	def on_write(self, uc, access, address, size, value, user):
		"""
		Collect the words sent to the SHARC, undoing the loader's bit reversal.

		The result should equal the .ldr file next to the build.
		"""
		if address == SPI1_DATA:
			self.sharc.append(int("{:032b}".format(value & 0xFFFFFFFF)[::-1], 2))

	def boot(self):
		"""
		Run both loaders; returns True if the code got past them.

		False means it was still retrying the FPGA, which on the synth is a hang.
		"""
		self.uc.reg_write(UC_MIPS_REG_SP, 0x80078000)
		self.uc.reg_write(UC_MIPS_REG_GP, 0x80010000)
		self.uc.emu_start(START, END)
		return self.uc.reg_read(UC_MIPS_REG_PC) & 0xFFFFFFFF == END


def main():
	"""
	Boot one build and compare what each chip was sent with stock and with the .ldr.

	Without an .ldr beside the build, only the FPGA result is judged.
	"""
	path = sys.argv[1]
	with open(path, "rb") as fh:
		image = syx.decode(fh.read())
	official = stock.load(sys.argv[2])
	good = b"".join(official[i:i + 4][::-1] for i in range(*IMAGE_B, 4))
	board = Board(image, good)
	fpga = board.boot() and len(board.attempts) == 1
	sent = struct.pack("<%dI" % len(board.sharc), *board.sharc)
	ldr = os.path.splitext(path)[0] + ".ldr"
	want = None
	if os.path.exists(ldr):
		with open(ldr, "rb") as fh:
			want = fh.read()
	# the loader may clock out zeros before the stream itself
	lead = len(sent) - len(want or b"")
	sharc = want is None or lead >= 0 and sent[lead:] == want and not any(sent[:lead])
	print("%-42s FPGA %-28s SHARC %s (%d bytes)" % (
		os.path.basename(path),
		"loads first time" if fpga else "NEVER LOADS (would hang)",
		"no .ldr to compare" if want is None else "program correct" if sharc else "NOT LOADED",
		len(sent)))
	return 0 if fpga and sharc else 1


if __name__ == "__main__":
	sys.exit(main())
