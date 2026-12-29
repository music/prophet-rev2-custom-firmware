"""
sharc_program.py -- the SHARC's program: unpacking, editing and packing it again.

The ADSP-21479 (SHARC) runs the LFOs, envelopes, modulation matrix and effects. Its whole
program is stored inside the PIC32 image as an Analog Devices boot stream, which the PIC32
sends over SPI1 at power-on. The stream is

    boot kernel | second kernel with an unpacker | one compressed block | interrupt table

and the compressed block unpacks to the real program, itself a list of blocks. Every block
has a 12-byte header: type, count, address.
"""

import struct
import zlib

from . import mips
from .layout import FLASH, NEW_DATA, SHARC_CODE_END, SHARC_RAM_END, SHARC_STREAM

STOCK_STREAM, STOCK_LENGTH = 0x8C8CC, 0x12EA8   # where stock keeps the stream in the image
UPLOADER = 0x9D0E6438           # the PIC32 instructions that load the stream's address and length
KERNEL = 256 * 6                # bytes of boot kernel before the first block
PACKED_HEADER = 0x5138          # offset of the compressed block's header in the stream
STOCK_PACKED = 55127            # its size in stock
FINAL, ZEROS, ZEROS48, CODE, DATA, CODE48, COMPRESSED = 0, 1, 2, 3, 4, 5, 0x2000


def data_size(tag, count):
	"""
	Bytes of data that follow one block header.

	The padding differs per type: 16-bit data pads to 4 bytes and 48-bit data to an even
	number of instructions.
	"""
	return {FINAL: KERNEL, CODE: (count * 2 + 3) // 4 * 4, DATA: count * 4,
	        CODE48: (count + 1) // 2 * 12, COMPRESSED: (count + 3) // 4 * 4}.get(tag, 0)


def blocks(buf, start=0):
	"""
	Walk a list of blocks, yielding (offset, type, count, address).

	Raises on an unknown type, so a wrong start or a damaged stream cannot pass unnoticed.
	"""
	p = start
	while p < len(buf):
		tag, count, addr = struct.unpack_from("<III", buf, p)
		if tag not in (FINAL, ZEROS, ZEROS48, CODE, DATA, CODE48, COMPRESSED):
			raise ValueError("bad block type 0x%x at 0x%x" % (tag, p))
		yield p, tag, count, addr
		p += 12 + data_size(tag, count)
	if p != len(buf):
		raise ValueError("stream overruns its end by %d bytes" % (p - len(buf)))


def swap32(buf):
	"""
	Reverse the bytes of every 32-bit word.

	The compressed data is stored that way round compared with a normal zlib stream.
	"""
	buf = buf + bytes(-len(buf) % 4)
	return b"".join(buf[i:i + 4][::-1] for i in range(0, len(buf), 4))


def stock_stream(image):
	"""
	The boot stream as the official firmware stores it.

	Its kernels and its ending are reused unchanged.
	"""
	return image[STOCK_STREAM:STOCK_STREAM + STOCK_LENGTH]


def unpack(stream):
	"""
	Decompress the program inside a boot stream.

	zlib verifies its own checksum on the way.
	"""
	for p, tag, count, _ in blocks(stream, KERNEL):
		if tag == COMPRESSED:
			return zlib.decompress(swap32(stream[p + 12:p + 12 + data_size(tag, count)])[:count])
	raise ValueError("no compressed block")


def compress(program, room):
	"""
	Compress a program into at most `room` bytes.

	The size keeps the stock size's remainder modulo 12, because whether the boot kernel cares
	about that is unknown; empty deflate blocks of 5 bytes make up the difference. Several
	settings are tried because zlib builds differ in how well they compress. The first one,
	with the original zlib, gives the exact bytes that were tested on a synth.
	"""
	smallest = None
	for memory in (8, 9, 7):
		for split in (len(program) // 2, len(program) // 3, len(program) // 5):
			c = zlib.compressobj(9, zlib.DEFLATED, 13, memory)
			head = c.compress(program[:split]) + c.flush(zlib.Z_SYNC_FLUSH)
			tail = c.compress(program[split:]) + c.flush()
			while (len(head) + len(tail)) % 12 != STOCK_PACKED % 12:
				head += b"\x00\x00\x00\xff\xff"
			packed = head + tail
			assert zlib.decompress(packed) == program
			if len(packed) <= room:
				return packed
			smallest = min(smallest or len(packed), len(packed))
	raise SystemExit("The SHARC program is %d bytes too long for its flash. Raise NEW_DATA in rev2fw/layout.py." % (smallest - room))


def make_stream(image, program):
	"""
	The full boot stream for a program: stock kernels, new contents, stock ending.

	Only the compressed data and its byte count differ from stock.
	"""
	stock = stock_stream(image)
	tag, count, info = struct.unpack_from("<III", stock, PACKED_HEADER)
	assert (tag, count) == (COMPRESSED, STOCK_PACKED)
	start, ending = stock[:PACKED_HEADER], stock[PACKED_HEADER + 12 + STOCK_PACKED + 1:]
	packed = compress(program, NEW_DATA - SHARC_STREAM - len(start) - len(ending) - 16)
	assert -len(packed) % 4 == info & 0xFFFF        # pad count, unchanged by design
	stream = start + struct.pack("<III", tag, len(packed), info) + swap32(packed) + ending
	list(blocks(stream, KERNEL))                    # raises if the structure is wrong
	return stream


def store(image, stream):
	"""
	Put a stream in erased flash and point the PIC32's uploader at it.

	Moved because the stock location ends right where the PIC32's own code begins.
	"""
	at = SHARC_STREAM - FLASH
	assert len(stream) % 4 == 0 and SHARC_STREAM + len(stream) <= NEW_DATA
	assert set(image[at:]) == {0xFF}
	out = bytearray(image)
	old = struct.unpack_from("<4I", out, UPLOADER - FLASH)
	assert old == (0x3C119D09, 0x2631C8CC, 0x3C140001, 0x26942EA8)
	hi, lo = mips.hi_lo(SHARC_STREAM)
	n_hi, n_lo = mips.hi_lo(len(stream))
	struct.pack_into("<4I", out, UPLOADER - FLASH, 0x3C110000 | hi, 0x26310000 | lo, 0x3C140000 | n_hi, 0x26940000 | n_lo)
	out[at:at + len(stream)] = stream
	return bytes(out)


class SharcProgram:
	"""
	The unpacked program being edited.

	Edits name what they expect to find, and additions are checked against everything already
	there, so two features cannot quietly overwrite each other.
	"""

	def __init__(self, program):
		"""
		Work on a copy of an unpacked program.

		See unpack().
		"""
		self.bytes = bytearray(program)

	def _find(self, tag, address, count, size):
		"""
		Offset of `count` consecutive items in a block of the given type.

		Raises if the address is not in one, which means it is wrong.
		"""
		for p, t, n, start in blocks(self.bytes):
			if t == tag and start <= address and address + count <= start + n:
				return p + 12 + size * (address - start)
		raise ValueError("0x%x is not in the program" % address)

	def code(self, address, count):
		"""
		`count` 16-bit words of program memory.

		Lets a feature reuse stock instructions from the user's file instead of carrying a copy.
		"""
		return struct.unpack_from("<%dH" % count, self.bytes, self._find(CODE, address, count, 2))

	def replace_code(self, address, old, new):
		"""
		Replace 16-bit words of program memory.

		`old` is what stock holds there; anything else is an error.
		"""
		assert self.code(address, len(old)) == tuple(old), hex(address)
		struct.pack_into("<%dH" % len(new), self.bytes, self._find(CODE, address, len(new), 2), *new)

	def replace_data(self, address, old, new):
		"""
		Replace 32-bit words of an initialised data table.

		For jump tables and constants.
		"""
		at = self._find(DATA, address, len(old), 4)
		assert struct.unpack_from("<%dI" % len(old), self.bytes, at) == tuple(old), hex(address)
		struct.pack_into("<%dI" % len(new), self.bytes, at, *new)

	def _append(self, tag, address, count, data, end):
		"""
		Add a block after checking that nothing else is loaded to the same place.

		The numeric ranges of program and data memory do not overlap, so one test serves both.
		"""
		assert address + count <= end, "0x%x runs past its area" % address
		for _, _, n, start in blocks(self.bytes):
			assert start + n <= address or start >= address + count, "0x%x overlaps 0x%x" % (address, start)
		self.bytes += struct.pack("<III", tag, count, address) + data

	def add_code(self, address, words):
		"""
		Add program memory: a list of 16-bit words, even in number.

		The loader stores this kind of block in pairs.
		"""
		assert len(words) % 2 == 0
		self._append(CODE, address, len(words), struct.pack("<%dH" % len(words), *words), SHARC_CODE_END)

	def add_data(self, address, values):
		"""
		Add an initialised table of floats and 32-bit integers.

		The type of each value decides how it is stored.
		"""
		data = b"".join(struct.pack("<f" if isinstance(v, float) else "<I", v) for v in values)
		self._append(DATA, address, len(values), data, SHARC_RAM_END)

	def add_zeros(self, address, count):
		"""
		Reserve data memory that is cleared at power-on.

		RAM holds random contents otherwise.
		"""
		self._append(ZEROS, address, count, b"", SHARC_RAM_END)
