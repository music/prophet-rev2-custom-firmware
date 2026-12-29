"""
safety.py -- the checks every build must pass before it is written to disk.

The synth accepts ANY update file whose checksum is right, even if its code is broken.
Recovery then depends on the bootloader, which lives in a separate flash area that no update
file can reach, but that running code could erase. These checks refuse a build that could
take recovery away. They cannot tell whether the firmware works.
"""

import struct

from .layout import FLASH

RECEIVER = (0x9D0C5838, 0x9D0C5FBC)     # the code that receives updates
FPGA_IMAGES = (0x9D001480, 0x9D08C8CC)  # if the one in use is altered, the synth never starts
NVM_REGISTERS = range(0x600, 0x6A0)     # flash controller, relative to 0xBF800000
UNLOCK_KEYS = (0xAA996655, 0x556699AA)


def flash_write_signs(image):
	"""
	Addresses of code that looks like it writes the internal flash.

	Looks for the flash controller's registers and its unlock keys. A scan cannot see an
	address computed at run time, so this is a strong tripwire rather than a proof.
	"""
	words = struct.unpack("<%dI" % (len(image) // 4), image)
	found = set()
	for i, w in enumerate(words):
		if w in UNLOCK_KEYS:
			found.add(FLASH + 4 * i)
		if w >> 26 != 0x0F:
			continue
		reg, high = w >> 16 & 31, (w & 0xFFFF) << 16
		for x in words[i + 1:i + 16]:
			if x >> 21 & 31 != reg or x >> 26 not in (9, 13, 0x23, 0x28, 0x29, 0x2B):
				continue
			low = x & 0xFFFF
			addr = high | low if x >> 26 == 13 else (high + low - (low >> 15 << 16)) & 0xFFFFFFFF
			if addr in UNLOCK_KEYS or (addr & 0xDFFFFFFF) - 0x9F800000 in NVM_REGISTERS:
				found.add(FLASH + 4 * i)
	return found


def check(image, stock):
	"""
	Compare a build with the official image; returns [(description, passed)].

	Stock itself contains some of the signs, because its reset routine uses the same keys, so
	only new ones count.
	"""
	new = sorted(flash_write_signs(image) - flash_write_signs(stock))
	same = lambda area: image[area[0] - FLASH:area[1] - FLASH] == stock[area[0] - FLASH:area[1] - FLASH]
	return [
		("image is exactly 1 MB", len(image) == len(stock)),
		("no new code that writes internal flash %s" % ([hex(x) for x in new[:4]] or ""), not new),
		("update receiver is intact", same(RECEIVER)),
		("FPGA images are intact", same(FPGA_IMAGES)),
	]
