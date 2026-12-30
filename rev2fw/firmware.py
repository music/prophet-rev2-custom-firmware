"""
firmware.py -- puts the features together into one image.

Always included: the Multi Mode channel fix and LFO Shape Mod. The others are optional.
"""

import hashlib

from . import bbd_delay, channel_fix, hall_reverb, layout, lfo_shape, mips, osc_slop, patch_recall, program_number, sharc_program, syx

OPTIONAL = {
	"slop": "Osc Slop also moves the filter and envelopes",
	"hall": "hall reverb instead of the stock Reverb",
	"bbd": "warm BBD delay instead of the stock one",
	"recall": "Patch Recall (MISC PARAMS + COMPARE, or CC 80)",
	"number": "program number follows MIDI program changes in Multi Mode",
}

# SHA-256 of the update files that have run on a real synth, by optional features.
TESTED = {
	("bbd", "hall", "number", "recall", "slop"): "e7094638757f2856570dceaec558828089d6e857ac9bfb9668c0925bd835cae3",
	("bbd", "hall", "recall", "slop"): "9f66ebeb3c409b6a0c090ce2c29f927ecdbc3da658829ea9be2853bffc0b2550",
	("bbd", "hall", "slop"): "999d61177dfbca5219b8ee958c91a8ede78e0736cd0695b0b2a6d49d4ffd2a28",
	("hall", "slop"): "e9be1274e61d5853782eae124fc6e44dfcbf90cbac0827731367fda3bdfedebb",
	("slop",): "fff61f61b701c9d87d62fdaafba1cc6b463ed55941feaf4c42b1e07382ec617a",
}

# The same builds, independent of how zlib packed the SHARC program: see Build.contents.
TESTED_CONTENTS = {
	("bbd", "hall", "number", "recall", "slop"): "81be7bc40b4e5893694b408a87e1ce087ed3189705d59b9bd98c460e6d439c81",
	("bbd", "hall", "recall", "slop"): "347abadf2ddcacf76f9953f8a9919872448a89c13b13b104c6487d679f9890cb",
	("bbd", "hall", "slop"): "2313c7ee40e9e62fa4d4ce6639bf04e087c86390575a9ec4bdb525d3d0136440",
	("hall", "slop"): "e2c5f9b14bcd1f1cc07ec30a880f5f5d37740ffe8dc71703e3e61d12f4009cfb",
	("slop",): "c0c3a04c54d67e24191d88943785e51efad1a99eeed25a0d5ab97fdf4177d2ff",
}


class Build:
	"""
	One finished firmware: the image, the SHARC boot stream and the effect listings.

	The stream and listings are only needed by the checks.
	"""

	def __init__(self, stock, features):
		"""
		Build from the official image and a collection of optional feature names.

		SHARC changes come first, because the packed program must be in place before the PIC32
		patches claim the flash after it.
		"""
		self.features = tuple(sorted(features))
		self.listings = {}
		program = sharc_program.SharcProgram(sharc_program.unpack(sharc_program.stock_stream(stock)))
		lfo_shape.apply_sharc(program)
		if "slop" in features:
			osc_slop.apply(program)
		lfo_shape.reserve_ram(program)
		if "hall" in features:
			self.listings["hall"] = hall_reverb.apply(program)
		if "bbd" in features:
			self.listings["bbd"] = bbd_delay.apply(program)
		self.stream = sharc_program.make_stream(stock, bytes(program.bytes))

		image = mips.Image(sharc_program.store(stock, self.stream))
		channel_fix.apply(image)
		lfo_shape.apply_pic32(image)
		if "recall" in features:
			patch_recall.apply(image)
		if "number" in features:
			program_number.apply(image)
		self.image = bytes(image.bytes)
		self.file = syx.encode(self.image)
		self.sha256 = hashlib.sha256(self.file).hexdigest()
		self.contents = self._contents()

	def _contents(self):
		"""
		A fingerprint of what the build does, whatever bytes zlib produced.

		Covers the unpacked SHARC program and the image without the packed one. The stream's
		length is stored in the uploader's instructions, so those are left out too.
		"""
		rest = bytearray(self.image)
		at = layout.SHARC_STREAM - layout.FLASH
		rest[at:at + len(self.stream)] = b"\xff" * len(self.stream)
		at = sharc_program.UPLOADER - layout.FLASH
		rest[at:at + 16] = bytes(16)
		return hashlib.sha256(sharc_program.unpack(self.stream) + rest).hexdigest()

	def verdict(self):
		"""
		One sentence on how this file relates to those that have run on a real synth.

		Python versions differ in the zlib library they use, so the same firmware can come out
		as slightly different bytes.
		"""
		if TESTED.get(self.features) == self.sha256:
			return "This exact file has been tested on a synth."
		if TESTED_CONTENTS.get(self.features) == self.contents:
			return ("Same firmware as the one tested on a synth, but your Python's zlib packed the SHARC program into "
				"different bytes. This exact file has NOT been tested on a synth.")
		return "This firmware has NOT been tested on a synth. Run tests/run_tests.py and read docs/flashing.md first."
