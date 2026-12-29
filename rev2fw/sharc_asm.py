"""
sharc_asm.py -- a text assembler for the SHARC instructions our effects need.

Use this for new SHARC code. Source lines are written exactly as Ghidra prints them
(without the leading MOVE/COMP/SCOMP word), so its disassembly can be compared with the
source line by line: see sharc_checks/check_listing.py. Only the instructions we needed are
known; anything else stops the build. Add new ones in SINGLE, compute_bits or move_words.

Three chip rules are enforced, because an emulator would not notice them being broken:
  * the last four instructions of a loop are stored in the long 48-bit form,
  * no jump sits in the last three instructions of a loop,
  * an outer loop ends at least two instructions after the loop inside it.

Syntax: "name:" is a label, ";" starts a comment, "DO 8 UNTIL name" repeats everything up
to the label `name`, and constants may be floats (F1 = 0.5) or names passed to assemble().
"""

import re
import struct

CONDITIONS = {"EQ": 0x00, "LT": 0x01, "LE": 0x02, "NE": 0x10, "GE": 0x11, "GT": 0x12, None: 0x1F}
SHORT = {0x001: 0, 0x002: 1, 0x021: 2, 0x00A: 3, 0x040: 12, 0x081: 8, 0x082: 9, 0x0CA: 10, 0x130: 15}
RETURN = {"JUMP (M14,I12) (DB)": (0x083F, 0x343F), "RFRAME": (0x1901,)}     # how compiled functions return
REG = r"([RF]\d+)"
SINGLE = (
	(r"%s = %s \* %s \(SSI\)" % (REG, REG, REG), 0x170), (r"%s = %s \* %s" % (REG, REG, REG), 0x130),
	(r"(F\d+) = (F\d+) \+ (F\d+)", 0x081), (r"(F\d+) = (F\d+) - (F\d+)", 0x082),
	(r"(R\d+) = (R\d+) \+ (R\d+)", 0x001), (r"(R\d+) = (R\d+) - (R\d+)", 0x002),
	(r"(R\d+) = PASS (R\d+)", 0x021), (r"(R\d+) = TRUNC (F\d+)", 0x0CD), (r"(F\d+) = FLOAT (R\d+)", 0x0CA),
	(r"(F\d+) = RECIPS (F\d+)", 0x0C4),
	(r"(R\d+) = (R\d+) AND (R\d+)", 0x040), (r"(F\d+) = ABS (F\d+)", 0x0B0), (r"(F\d+) = CLIP (F\d+) BY (F\d+)", 0x0E3),
)


def number(name):
	"""
	The number in a register name.

	F3 and R3 are the same register seen as float or integer.
	"""
	return int(name[1:])


def ureg(name):
	"""
	A register's code in move instructions: R0-R15, then I0-I15, then M0-M15.

	Moves use one numbering for all three kinds.
	"""
	return {"R": 0x00, "F": 0x00, "I": 0x10, "M": 0x20}[name[0]] + number(name)


def split(text):
	"""
	Split a parallel instruction at the commas outside brackets.

	The arithmetic comes first and the move last.
	"""
	return re.split(r",\s*(?![^(]*\))", text)


def compute_bits(parts):
	"""
	The 23-bit arithmetic field for one or two parallel operations, or None.

	Two operations are possible as sum-and-difference of the same pair, or as a
	multiplication beside an addition with inputs from fixed register groups.
	"""
	if len(parts) == 2:
		m = re.fullmatch(r"F(\d+) = F(\d+) \+ F(\d+)\|F(\d+) = F(\d+) - F(\d+)", "|".join(parts))
		if m:
			a, x, y, s, x2, y2 = map(int, m.groups())
			assert (x, y) == (x2, y2), parts
			return 0x0F << 16 | s << 12 | a << 8 | x << 4 | y
		m = re.fullmatch(r"F(\d+) = F(\d+) \* F(\d+)\|F(\d+) = F(\d+) ([-+]) F(\d+)", "|".join(parts))
		assert m, parts
		p, a, b, d, x, y = (int(m[i]) for i in (1, 2, 3, 4, 5, 7))
		assert a < 4 <= b < 8 <= x < 12 <= y and p != d, parts
		return (0x58 if m[6] == "+" else 0x59) << 16 | p << 12 | d << 8 | a << 6 | (b - 4) << 4 | (x - 8) << 2 | y - 12
	assert len(parts) == 1, parts
	m = re.fullmatch(r"COMP\(%s, %s\)" % (REG, REG), parts[0])
	if m:
		return (0x08A if m[1][0] == "F" else 0x00A) << 12 | number(m[1]) << 4 | number(m[2])
	for pattern, op in SINGLE:
		m = re.fullmatch(pattern, parts[0])
		if m:
			g = [number(x) for x in m.groups()]
			return op << 12 | g[0] << 8 | g[1] << 4 | (g[2] if len(g) > 2 else 0)
	return None


def constant(text, names):
	"""
	A 32-bit constant from a hex or decimal integer, a float or a known name.

	Anything with a decimal point becomes its IEEE bit pattern.
	"""
	value = names[text] if text in names else (float(text) if "." in text or "e-" in text else int(text, 0))
	return struct.unpack("<I", struct.pack("<f", value))[0] if isinstance(value, float) else value & 0xFFFFFFFF


def move_words(text, compute, condition, long):
	"""
	Encode a memory or register move, with or without arithmetic beside it.

	Short forms are used only when there is no arithmetic and `long` is false.
	"""
	bits = compute or 0
	cond = CONDITIONS[condition]
	m = re.fullmatch(r"(\w+) = DM\((\S+),(\S+)\)|DM\((\S+),(\S+)\) = (\w+)", text)
	if m:
		write = m[1] is None
		reg, a, b = (m[6], m[4], m[5]) if write else (m[1], m[2], m[3])
		post = a[0] == "I"
		index, by = (a, b) if post else (b, a)
		i = number(index)
		assert i < 8 and not (write and reg[0] in "IM" and number(reg) < 8), "one address unit cannot do both: " + text
		assert not (reg == index and not write), text
		if by[0] == "M":
			if not compute and not long and post and reg[0] in "RF" and condition is None:
				return [0x9000 | i << 9 | number(by) << 6 | write << 5 | 0x10 | number(reg)]
			first = 0x4000 | post << 12 | i << 9 | number(by) << 6 | cond << 1
			second = write << 15 | ureg(reg) << 7
			if not compute and not long:
				return [first, second | 0x3F]
			return [first, second | bits >> 16, bits & 0xFFFF]
		assert not post and condition is None, text
		offset = int(by, 0)
		if not compute and not long and -64 <= offset < 64:
			return [0x9008 | i << 9 | write << 8, ureg(reg) << 7 | offset & 0x7F]
		if not compute:
			return [0xA000 | i << 9 | write << 8 | ureg(reg), offset >> 16 & 0xFFFF, offset & 0xFFFF]
		assert -32 <= offset < 32 and reg[0] in "RF", text
		return [0x6000 | i << 9 | write << 7 | 0x3E | (offset & 63) >> 5, (offset & 31) << 11 | number(reg) << 7 | bits >> 16,
			bits & 0xFFFF]
	m = re.fullmatch(r"([RFIM]\d+) = ([RFIM]\d+)", text)
	assert m and condition is None, "cannot assemble: " + text
	src, dst = ureg(m[2]), ureg(m[1])
	first = 0x7000 | (src >> 2) << 6 | cond << 1 | src >> 1 & 1
	second = (src & 1) << 15 | dst << 7
	return [first, second | 0x3F] if not compute and not long else [first, second | bits >> 16, bits & 0xFFFF]


def encode(text, names, long):
	"""
	Encode one instruction other than a jump or a loop; returns its 16-bit words.

	`long` asks for the 48-bit form, needed near the end of loops.
	"""
	if text == "NOP":
		return [0, 0, 0] if long else [0x0001]
	if text in RETURN:
		return list(RETURN[text])
	m = re.fullmatch(r"MODIFY\(I(\d+),(\S+)\)", text)
	if m:
		if re.fullmatch(r"M\d+", m[2]):
			raise ValueError("use a constant or a post-modify: " + text)
		value = constant(m[2], names)
		assert int(m[1]) < 8, text
		return [0x1600 | int(m[1]), value >> 16, value & 0xFFFF]
	m = re.fullmatch(r"([RFIM]\d+) = (-?[\d.][\w.]*(?:e-?\d+)?|[a-z]\w*)", text)
	if m:
		value = constant(m[2], names)
		return [0x0F00 | ureg(m[1]), value >> 16, value & 0xFFFF]
	condition = None
	m = re.fullmatch(r"IF (\w+) (.*)", text)
	if m:
		condition, text = m[1], m[2]
	parts = split(text)
	is_move = "DM(" in parts[-1] or re.fullmatch(r"[RFIM]\d+ = [RFIM]\d+", parts[-1])
	arithmetic = parts[:-1] if is_move else parts
	bits = compute_bits(arithmetic) if arithmetic else None
	assert bits is not None or not arithmetic, "cannot assemble: " + text
	if is_move:
		return move_words(parts[-1], bits, condition, long)
	op, dst, x, y = bits >> 12, bits >> 8 & 15, bits >> 4 & 15, bits & 15
	if not long and condition is None:
		if op in SHORT and (op in (0x021, 0x0CA) or op == 0x00A or dst == x):
			first, second = (dst, x) if op in (0x021, 0x0CA) else (x, y)
			return [0xC000 | SHORT[op] << 8 | first << 4 | second]
		return [0x0180 | bits >> 16, bits & 0xFFFF]
	return [0x0100 | CONDITIONS[condition] << 1, bits >> 16, bits & 0xFFFF]


def assemble(source, base, names=None):
	"""
	Assemble a program; returns (16-bit words, [(address, source text)]).

	Two passes: instruction lengths do not depend on addresses, so the first pass places
	the labels and the second fills in jumps and loop ends.
	"""
	names = names or {}
	items, labels, loops = [], {}, []
	for line in source.splitlines():
		line = line.split(";")[0].strip()
		if line.endswith(":"):
			assert line[:-1] not in labels, line
			labels[line[:-1]] = len(items)
		elif line:
			items.append(line)
	long = set()
	for at, text in enumerate(items):
		m = re.fullmatch(r"DO (\d+) UNTIL (\w+)", text)
		if m:
			end = labels[m[2]] - 1          # the loop's last instruction
			loops.append((at, end))
			long.update(range(max(at + 1, end - 3), end + 1))
			for x in items[max(at + 1, end - 2):end + 1]:
				assert "JUMP" not in x and not x.startswith("DO"), "branch too near a loop's end: " + x
	for a, end in loops:
		for b, inner in loops:
			assert not a < b < end or end >= inner + 2, "outer loop ends too close to the inner one"
	words, listing, starts = [], [], []
	for at, text in enumerate(items):
		starts.append(len(words))
		if re.match(r"DO |(IF \w+ )?JUMP \w", text):
			words.append([0, 0, 0])
		else:
			words.append(encode(text, names, at in long))
		starts[-1] = sum(len(w) for w in words[:-1])
	starts.append(sum(len(w) for w in words))
	for at, text in enumerate(items):
		m = re.fullmatch(r"DO (\d+) UNTIL (\w+)", text)
		if m:
			rel, count = starts[labels[m[2]] - 1] - starts[at], int(m[1])
			words[at] = [0x0C00 | count >> 8, (count & 255) << 8 | rel >> 16, rel & 0xFFFF]
			text = "DO LCNTR = 0x%x,DO (0x%08x) UNTIL LCE" % (count, base + starts[labels[m[2]] - 1])
		m = re.fullmatch(r"(?:IF (\w+) )?JUMP (\w+)", text)
		if m:
			target = base + starts[labels[m[2]]] if m[2] in labels else constant(m[2], names)
			rel = target - (base + starts[at]) & 0xFFFFFF
			words[at] = [0x0700 | CONDITIONS[m[1]] << 1, rel >> 16, rel & 0xFFFF]
			text = "JUMP %s(0x%08x)" % ("IF %s " % m[1] if m[1] else "", target)
		elif re.fullmatch(r"([RFIM]\d+) = (-?[\d.][\w.]*(?:e-?\d+)?|[a-z]\w*)|MODIFY\(I\d+,\S+\)", text):
			value = words[at][1] << 16 | words[at][2]
			text = re.sub(r"(= |,)[^=,]*$", lambda q: "%s0x%x" % (q[1], value) + ")" * text.endswith(")"), text)
		listing.append((base + starts[at], text))
	flat = [w for item in words for w in item]
	return flat + [0x0001] * (len(flat) % 2), listing
