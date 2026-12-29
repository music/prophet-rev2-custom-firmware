#!/usr/bin/env python3
"""
translate_stock.py -- turn the Rev2's own reverb and BBD delay code into C.

Exists so new effects are compared with exactly what the synth runs, not with an
imitation. The output contains translated Sequential code: never commit or share it.
Two maths helpers (division and sine) are replaced with the computer's own; everything
else is translated instruction by instruction, including parallel moves (all reads
happen before any write) and delayed branches. Unknown instructions stop the script.

Usage: python3 translate_stock.py <listing.txt> <sharc_program.bin> <output.c>
"""

import os
import re
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from rev2fw import sharc_program

FUNCTIONS = {
	0x128264: "reverb_block", 0x128625: "reverb_setup", 0x1285EB: "reverb_reset", 0x1285AB: "reverb_decay",
	0x128748: "reverb_tone", 0x124E0B: "bbd_block", 0x125525: "bbd_setup", 0x1255A3: "bbd_filter",
	0x12520B: "bbd_feedback",
}
DIVIDE, SINE = 0x1243ED, 0x12BC74
CONDITIONS = {"EQ": "az", "NE": "!az", "LT": "(an && !az)", "GE": "(!an || az)", "GT": "(!an && !az)",
	"LE": "(an || az)", "SZ": "sz", "NOT SZ": "!sz", "NOT AV": "1"}


def reg(name):
	"""
	C spelling of a register; F0 and R0 are the same storage seen as float or integer.

	M5-M7 and M13-M15 are constants the compiled code relies on, set up in the runtime.
	"""
	kind, number = name[0], int(name[1:])
	return {"F": "r[%d].f", "R": "r[%d].i", "I": "ix[%d]", "M": "mx[%d]"}[kind] % number


def number(text):
	"""
	A constant as a C signed 32-bit integer.

	The listing writes negative numbers both as -0x15 and as 0xffffffeb.
	"""
	value = int(text, 16) & 0xFFFFFFFF
	return str(value - (value >> 31 << 32)) if value != 0x80000000 else "INT32_MIN"


def operand(text):
	"""
	An index offset: either a register or a constant.

	Memory operands allow both.
	"""
	return reg(text) if re.fullmatch(r"[IM]\d+", text) else number(text)


def split(text):
	"""
	Split a parallel instruction at the commas that are not inside brackets.

	Each part becomes one compute or one move.
	"""
	parts, depth, start = [], 0, 0
	for i, ch in enumerate(text):
		depth += (ch == "(") - (ch == ")")
		if ch == "," and depth == 0:
			parts.append(text[start:i].strip())
			start = i + 1
	return parts + [text[start:].strip()]


def compute(text):
	"""
	Translate an arithmetic part; returns (reads, writes) or None if it is not arithmetic.

	`reads` stores results in temporaries, `writes` commits them, so parallel parts
	never see each other's results.
	"""
	r = r"([RF]\d+)"
	m = re.fullmatch(r"COMP(U?)\(%s, ?%s\)" % (r, r), text)
	if m:
		a, b = reg(m[2]), reg(m[3])
		if m[1]:
			a, b = "(uint32_t)" + a, "(uint32_t)" + b
		return ["taz = %s == %s; tan_ = %s < %s; setf = 1;" % (a, b, a, b)], []
	m = re.fullmatch(r"BTST %s BY (0x[0-9a-f]+)" % r, text)
	if m:
		return ["tsz = !(%s >> %s & 1); sets = 1;" % (reg(m[1]), number(m[2]))], []
	m = re.fullmatch(r"%s = (.*)" % r, text)
	if not m:
		return None
	dst, body, isf = m[1], m[2], m[1][0] == "F"
	alu, shift, expr = True, False, None
	c = r"(-?0x[0-9a-f]+|\d+)"
	for pattern, make in (
		(r"%s \* %s \(SSI\)" % (r, r), lambda q: "(int32_t)((uint32_t)%s * (uint32_t)%s)" % (reg(q[1]), reg(q[2]))),
		(r"%s \* %s" % (r, r), lambda q: "%s * %s" % (reg(q[1]), reg(q[2]))),
		(r"%s ([-+]) %s" % (r, r), lambda q: "%s %s %s" % (reg(q[1]), q[2], reg(q[3]))),
		(r"%s ([-+]) %s" % (r, c), lambda q: "%s %s %s" % (reg(q[1]), q[2], number(q[3]))),
		(r"%s AND %s" % (r, r), lambda q: "%s & %s" % (reg(q[1]), reg(q[2]))),
		(r"PASS %s" % r, lambda q: reg(q[1])),
		(r"-%s" % r, lambda q: "-" + reg(q[1])),
		(r"ABS %s" % r, lambda q: "fabsf(%s)" % reg(q[1])),
		(r"FLOAT %s" % r, lambda q: "(float)%s" % reg(q[1])),
		(r"MANT %s" % r, lambda q: "0"),      # only used to flag infinities; the value is never read
		(r"TRUNC %s" % r, lambda q: "(int32_t)%s" % reg("F" + q[1][1:])),
		(r"(MIN|MAX)\(%s, %s\)" % (r, r), lambda q: "%s %s %s ? %s : %s" % (reg(q[2]), "<" if q[1] == "MIN" else ">",
			reg(q[3]), reg(q[2]), reg(q[3]))),
		(r"CLIP %s BY %s" % (r, r), lambda q: "clipf(%s, %s)" % (reg(q[1]), reg(q[2]))),
		(r"SCALB %s BY %s" % (r, r), lambda q: "ldexpf(%s, %s)" % (reg(q[1]), reg(q[2]))),
		(r"LSHIFT %s BY %s" % (r, c), lambda q: "lshift(%s, %s)" % (reg(q[1]), number(q[2]))),
		(r"BTGL %s BY %s" % (r, c), lambda q: "%s ^ (1 << %s)" % (reg(q[1]), number(q[2]))),
		(r"FEXT %s BY %s:%s" % (r, c, c), lambda q: "(int32_t)((uint32_t)%s >> %s & ((1u << %s) - 1))" % (
			reg(q[1]), number(q[2]), number(q[3]))),
	):
		q = re.fullmatch(pattern, body)
		if q:
			expr = make(q)
			alu = "*" not in expr and "lshift" not in expr and "^" not in expr and "FEXT" not in body
			shift = not alu and "*" not in expr
			break
	if expr is None:
		return None
	t = "t%s%s" % (dst[0].lower(), dst[1:])
	reads = ["%s %s = %s;" % ("float" if isf else "int32_t", t, expr)]
	if alu:
		reads.append("taz = %s == 0; tan_ = %s < 0; setf = 1;" % (t, t))
	if shift:
		reads.append("tsz = %s == 0; sets = 1;" % t)
	return reads, ["%s = %s;" % (reg(dst), t)]


def address(inside):
	"""
	Translate a DM(...) operand; returns (address expression, update statement or None).

	DM(Mx,Iy) and DM(0x4,Iy) offset without changing Iy; DM(Iy,...) uses Iy, then moves it.
	"""
	parts = [p.strip() for p in inside.split(",")]
	if len(parts) == 1:
		return number(parts[0]), None
	if parts[0][0] == "I":
		return reg(parts[0]), "%s += %s;" % (reg(parts[0]), operand(parts[1]))
	return "%s + %s" % (operand(parts[0]), reg(parts[1])), None


def move(text, serial):
	"""
	Translate a register, memory or address-update part into (reads, writes).

	`serial` keeps temporaries of parallel moves apart.
	"""
	n = "%d" % serial
	m = re.fullmatch(r"(?:(I\d+) = )?MODIFY\((I\d+),([^)]+)\)", text)
	if m:
		return ["int32_t m%s = %s + %s;" % (n, reg(m[2]), operand(m[3]))], ["%s = m%s;" % (reg(m[1] or m[2]), n)]
	m = re.fullmatch(r"DM\(([^)]+)\) = (\S+)", text)
	if m:
		where, update = address(m[1])
		value = reg(m[2]).replace(".f", ".i") if re.fullmatch(r"[RFIM]\d+", m[2]) else number(m[2])
		return ["int32_t a%s = %s, v%s = %s;" % (n, where, n, value)], ["dm[a%s & MASK] = v%s;" % (n, n)] + ([update] if update else [])
	m = re.fullmatch(r"([RFIM]\d+) = DM\(([^)]+)\)", text)
	if m:
		where, update = address(m[2])
		target = reg(m[1]).replace(".f", ".i")
		return ["int32_t v%s = dm[(%s) & MASK];" % (n, where)], ([update] if update else []) + ["%s = v%s;" % (target, n)]
	m = re.fullmatch(r"([RFIM]\d+) = ([RFIM]\d+|-?0x[0-9a-f]+)", text)
	if m:
		value = reg(m[2]).replace(".f", ".i") if m[2][0] in "RFIM" else number(m[2])
		return ["int32_t v%s = %s;" % (n, value)], ["%s = v%s;" % (reg(m[1]).replace(".f", ".i"), n)]
	return None


def instruction(text):
	"""
	Translate one non-branching instruction to a C block.

	Raises on anything unknown: a silent gap would make the reference wrong.
	"""
	text = text.lstrip("_").strip()
	if text == "NOP":
		return ";"
	if text == "RFRAME":
		return "{ ix[7] = ix[6]; ix[6] = dm[ix[6] & MASK]; }"
	kind, body = text.split(" ", 1)
	assert kind in ("MOVE", "COMP", "SCOMP", "SHIFT", "MODIFY"), text
	condition = None
	m = re.match(r"IF (NOT \w+|\w+) (.*)", body)
	if m:
		condition, body = CONDITIONS[m[1]], m[2]
	reads, writes = [], []
	for serial, part in enumerate(split(body)):
		plain = re.fullmatch(r"[RF]\d+ = ([RF]\d+)", part)
		done = None if plain else compute(part)
		done = done or move(part, serial)
		if done is None:
			raise ValueError("cannot translate: " + text)
		reads += done[0]
		writes += done[1]
	code = "int taz = az, tan_ = an, tsz = sz; int setf = 0, sets = 0; %s %s if (setf) { az = taz; an = tan_; } if (sets) sz = tsz;" % (
		" ".join(reads), " ".join(writes))
	return "%s{ %s }" % ("if (%s) " % condition if condition else "", code)


def translate(entry, code):
	"""
	Translate one function; `code` is its list of (address, text).

	Loops become counted gotos, calls become C calls, and the two instructions after a
	delayed branch are executed before it, as the chip does.
	"""
	out, ends, i, targets = [], {}, 0, set()
	for _, text in code:
		m = re.search(r"JUMP.*\(0x([0-9a-f]+)\)", text)
		if m and "CJUMP" not in text:
			targets.add(int(m[1], 16))
	while i < len(code):
		at, text = code[i]
		if at in targets:
			out.append("L%x:;" % at)
		step = 1
		loop = re.fullmatch(r"DO LCNTR = (\S+),DO \(0x([0-9a-f]+)\) UNTIL LCE", text)
		if loop:
			count = reg(loop[1]) if loop[1][0] == "R" else number(loop[1])
			out.append("int n%x = %s; D%x:;" % (at, count, at))
			ends.setdefault(int(loop[2], 16), []).append(at)
		elif re.match(r"(C?JUMP|CALL)", text):
			delayed = "(DB)" in text
			slots = [instruction(code[i + 1][1]), instruction(code[i + 2][1])] if delayed else []
			assert not delayed or code[i + 1][1][0] == code[i + 2][1][0] == "_"
			m = re.match(r"(C?JUMP|CALL)(?: IF (NOT \w+|\w+))? \(([^)]+)\)", text)
			kind, condition, target = m[1], m[2], m[3]
			if kind == "JUMP":
				goto = "return;" if target == "M14,I12" else "goto L%x;" % int(target, 16)
				if condition:
					out.append("{ int go = %s; %s if (go) %s }" % (CONDITIONS[condition], " ".join(slots), goto))
				else:
					out.append(" ".join(slots) + " " + goto)
			else:
				if kind == "CJUMP":
					out.append("r[2].i = ix[6]; ix[6] = ix[7];")
				out += slots
				callee = int(target, 16)
				if callee == DIVIDE:
					out.append("r[0].f = r[4].f / r[8].f;")
				elif callee == SINE:
					out.append("r[0].f = sinf(r[4].f); ix[7] = ix[6]; ix[6] = dm[ix[6] & MASK];")
				else:
					out.append(FUNCTIONS[callee] + "_();")
			step = 3 if delayed else 1
		else:
			out.append(instruction(text))
		for done in range(i, i + step):
			for start in reversed(ends.pop(code[done][0], [])):
				out.append("if (--n%x > 0) goto D%x;" % (start, start))
		i += step
	return "static void %s_(void)\n{\n\t%s\n}\n" % (FUNCTIONS[entry], "\n\t".join(out))


RUNTIME = """/* Generated by translate_stock.py from the Rev2's SHARC program. Do not edit. */
#include <math.h>
#include <stdint.h>
#include <string.h>
#include "stock_effects.h"
#define MASK 0xfffff
typedef union { float f; int32_t i; } reg_t;
static reg_t r[16];
static int32_t ix[16], mx[16], dm[MASK + 1];
static int az, an, sz;

static float clipf(float x, float limit) { limit = fabsf(limit); return x > limit ? limit : x < -limit ? -limit : x; }
static int32_t lshift(int32_t x, int by) { return by >= 0 ? (int32_t)((uint32_t)x << by) : (int32_t)((uint32_t)x >> -by); }
"""

INTERFACE = """
/*
 * Reset the machine and run both effects' own setup code.
 * The register constants are the ones the compiled code depends on.
 */
void stock_init(void)
{
	memset(dm, 0, sizeof dm);
	memset(r, 0, sizeof r);
	memset(ix, 0, sizeof ix);
	memset(mx, 0, sizeof mx);
	for (unsigned i = 0; i < sizeof table_data / sizeof table_data[0]; i++) {
		dm[table_data[i][0]] = (int32_t)table_data[i][1];
	}
	mx[6] = mx[14] = 1;
	mx[7] = mx[15] = -1;
	ix[6] = 0xbd000;
	ix[7] = 0xbcf00;
	r[6].i = -31;
	r[7].i = 31;
	bbd_setup_();
	reverb_setup_();
	dm[0xb291e] = dm[0xb291f] = 0x8000;	/* start-up code at 0x1269f0 */
	float one = 1.0f;
	memcpy(&dm[0xb3b28], &one, 4);	/* effect level: fully wet, layer A */
}

/*
 * Call a translated routine the way the synth does: layer A in R4, a value in F8.
 * The frame registers are reset because the routines unwind them on return.
 */
static void call(void (*fn)(void), float value)
{
	ix[6] = 0xbd000;
	ix[7] = 0xbcf00;
	dm[0xbd000] = 0xbd100;
	r[4].i = 0;
	r[8].f = value;
	fn();
}

/*
 * One block of 16 stereo samples through one of the two effects.
 * Buffers hold 16 left samples, then 16 right, as in the synth.
 */
static void block(void (*fn)(void), const float *in, float *out)
{
	memcpy(&dm[0xb3bb2], in, 32 * sizeof(float));
	r[8].i = 0xb3bb2;
	r[12].i = 0xb3bf2;
	reg_t input = r[8];
	call(fn, input.f);
	memcpy(out, &dm[0xb3bf2], 32 * sizeof(float));
}

static float reverb_p1, reverb_p2;

void stock_reverb_params(int p1, int p2)
{
	reverb_p1 = p1 * 0.0033333f;
	reverb_p2 = p2 * 100.0f;
}

/*
 * The synth applies both knobs again before every block.
 * That matters: the tone filter only settles after repeated updates.
 */
void stock_reverb(const float *in, float *out)
{
	call(reverb_decay_, reverb_p1);
	call(reverb_tone_, reverb_p2);
	block(reverb_block_, in, out);
}

static float bbd_target = 22050.0f, bbd_now = 22050.0f;

void stock_bbd_params(float delay_samples, int p2)
{
	bbd_target = delay_samples;
	call(bbd_feedback_, p2 / 128.0f);
}

/*
 * The BBD needs its delay time smoothed and its filter updated before every block.
 * The smoothing repeats the stock code at 0x127113.
 */
void stock_bbd(const float *in, float *out)
{
	bbd_now += (bbd_target - bbd_now) * 0.015f;
	float rate = 32768.0f / bbd_now;
	memcpy(&dm[0xb291c], &rate, 4);
	call(bbd_filter_, 0.0f);
	block(bbd_block_, in, out);
}
"""


def main():
	"""
	Translate every needed function and write the C file with its data tables.

	Only tables the routines read are included, to keep the output small.
	"""
	functions, current = {}, None
	with open(sys.argv[1]) as fh:
		for line in fh:
			if line.startswith("; ===="):
				current = []
				continue
			m = re.match(r"sw:([0-9a-f]{8})  (.*)", line)
			if m and current is not None:
				current.append((int(m[1], 16), m[2].strip()))
				functions[current[0][0]] = current
	with open(sys.argv[2], "rb") as fh:
		program = fh.read()
	table = []
	for p, tag, count, addr in sharc_program.blocks(program):
		if tag == 4:
			words = struct.unpack_from("<%dI" % count, program, p + 12)
			table += [(addr + i, w) for i, w in enumerate(words) if 0xB2000 <= addr + i < 0xB6028 and w]
	with open(sys.argv[3], "w") as fh:
		fh.write(RUNTIME)
		fh.write("static const uint32_t table_data[][2] = {\n")
		fh.writelines("\t{ 0x%x, 0x%x },\n" % entry for entry in table)
		fh.write("};\n\n")
		fh.writelines("static void %s_(void);\n" % name for name in FUNCTIONS.values())
		for entry in FUNCTIONS:
			fh.write("\n" + translate(entry, functions[entry]))
		fh.write(INTERFACE)
	print("translated %d functions, %d instructions" % (len(FUNCTIONS), sum(len(functions[e]) for e in FUNCTIONS)))


if __name__ == "__main__":
	main()
