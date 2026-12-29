"""
syx.py -- the Rev2 OS update file format.

    F0 01 2F 7C | record[0] .. record[1023] | sum_lo sum_hi | F7

Each record is 1171 bytes on the wire and carries 1024 bytes of data, so an update is
exactly 1 MB: the whole program flash of the main processor (PIC32), starting at address
0x9d000000. Data is packed 7-in-8: one byte holding seven high bits, then seven 7-bit bytes.
Every record is packed on its own, so it ends in a short group of 3 bytes.

There is no encryption or signature. The only check is a 14-bit sum over the image.
"""

import struct

HEADER = bytes([0xF0, 0x01, 0x2F, 0x7C])
END = 0xF7
RECORD_DATA = 1024
RECORD_STREAM = 1171
IMAGE_SIZE = 1 << 20


class FormatError(Exception):
	"""
	Raised when a file is not a Rev2 OS update.

	Separate from ValueError so callers can turn it into a friendly message.
	"""


def unpack7(stream):
	"""
	Undo the 7-in-8 packing of one record.

	Bits 0-6 of each group's first byte are the high bits of the bytes that follow.
	"""
	out = bytearray()
	for base in range(0, len(stream), 8):
		high = stream[base]
		out += bytes(b | (high >> k & 1) << 7 for k, b in enumerate(stream[base + 1:base + 8]))
	return bytes(out)


def pack7(data):
	"""
	Pack one record for sending as SysEx, where every byte must be below 0x80.

	The last group is shorter when the length is not a multiple of 7, never padded.
	"""
	out = bytearray()
	for base in range(0, len(data), 7):
		chunk = data[base:base + 7]
		out.append(sum((b >> 7) << k for k, b in enumerate(chunk)))
		out += bytes(b & 0x7F for b in chunk)
	return bytes(out)


def checksum(image):
	"""
	The two bytes the synth compares after receiving an update.

	The image is summed as little-endian 16-bit words and the low 14 bits are kept. This only
	proves that the file arrived intact: the synth accepts broken code with a correct sum.
	"""
	total = sum(struct.unpack("<%dH" % (len(image) // 2), image)) & 0x3FFF
	return bytes([total & 0x7F, total >> 7])


def decode(data):
	"""
	Turn an update file into the 1 MB flash image.

	Checks everything there is to check, including the sum, so a damaged download stops here.
	"""
	if not data.startswith(HEADER) or data[-1] != END:
		raise FormatError("not a Prophet Rev2 OS update file")
	stream = data[len(HEADER):-1]
	if any(b & 0x80 for b in stream):
		raise FormatError("damaged file: a data byte is above 0x7f")
	if len(stream) != IMAGE_SIZE // RECORD_DATA * RECORD_STREAM + 2:
		raise FormatError("unexpected length: %d bytes" % len(data))
	image = b"".join(unpack7(stream[at:at + RECORD_STREAM]) for at in range(0, len(stream) - 2, RECORD_STREAM))
	if stream[-2:] != checksum(image):
		raise FormatError("damaged file: the checksum is wrong")
	return image


def encode(image):
	"""
	Turn a 1 MB flash image into an update file, checksum included.

	The exact inverse of decode(): the official file survives the round trip unchanged.
	"""
	if len(image) != IMAGE_SIZE:
		raise ValueError("an image must be exactly 1 MB")
	records = b"".join(pack7(image[at:at + RECORD_DATA]) for at in range(0, IMAGE_SIZE, RECORD_DATA))
	return HEADER + records + checksum(image) + bytes([END])
