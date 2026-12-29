#!/usr/bin/env python3
"""
translate_hall.py -- turn the built SHARC hall reverb back into C.

Exists so the firmware's own instructions can be heard and measured on a computer over long
stretches, which the emulator is too slow for. Uses Ghidra's disassembly of the finished
build, not the assembler's source, so an assembler mistake would not be hidden.

Usage: python3 translate_hall.py <hall .ldr> <output of EmulateHall.java> <output.c>
"""

import os
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import translate_stock
from translate_stock import sharc_program

ENTRY = 0x12C480
stock_compute = translate_stock.compute


def compute(text):
	"""
	The stock translator's arithmetic, plus RECIPS.

	The chip's RECIPS is only a rough first guess, about 8 bits, so it is made rough here
	too: the code must still be accurate after its own refinement.
	"""
	m = re.fullmatch(r"F(\d+) = RECIPS F(\d+)", text)
	if m:
		return ["float t = rough(1.0f / r[%s].f);" % m[2]], ["r[%s].f = t;" % m[1]]
	return stock_compute(text)


INTERFACE = """
/*
 * Start as the synth does: tables loaded, all variables and the delay memory cleared.
 */
void hall_synth_init(void)
{
	memset(dm, 0, sizeof dm);
	for (unsigned i = 0; i < sizeof table_data / sizeof table_data[0]; i++) {
		dm[table_data[i][0]] = (int32_t)table_data[i][1];
	}
	mx[5] = mx[13] = 0;
	mx[6] = mx[14] = 1;
	mx[7] = mx[15] = -1;
	dm[0xb3b28] = dm[0xb3b29] = 0x3f800000;
}

/*
 * Knob plus modulation of layer A, in the units the stock handlers store.
 */
void hall_synth_raw(float decay, float tone)
{
	memcpy(&dm[0xb2be2 + 0x8], &decay, 4);
	memcpy(&dm[0xb2be2 + 0x11], &tone, 4);
}

/*
 * The two knobs of layer A, as the stock handlers leave them for the reverb.
 */
void hall_synth_params(int p1, int p2)
{
	hall_synth_raw(p1 * 0.0033333f, p2 * 100.0f);
}

/*
 * One block of 16 left and 16 right samples through the synth's instructions.
 */
void hall_synth(const float *in, float *out)
{
	memcpy(&dm[0xb3bb2], in, 32 * sizeof(float));
	ix[6] = 0xbd000;
	ix[7] = 0xbcf00;
	r[4].i = 0;
	r[8].i = 0xb3bb2;
	r[12].i = 0xb3bf2;
	hall_();
	memcpy(out, &dm[0xb3bf2], 32 * sizeof(float));
}
"""


def main():
	"""
	Write the translated routine together with every data table of the build.

	The tables come from the build's own boot stream, as the synth would load them.
	"""
	translate_stock.compute = compute
	translate_stock.FUNCTIONS[ENTRY] = "hall" if ENTRY == 0x12C480 else "bbd"
	with open(sys.argv[2]) as fh:
		code = [(int(m[1], 16), m[2]) for m in (re.match(r"CODE (\w+) (.*)", line) for line in fh) if m]
	with open(sys.argv[1], "rb") as fh:
		stream = fh.read()
	program = sharc_program.unpack(stream)
	table = []
	for p, tag, count, addr in sharc_program.blocks(program):
		if tag == 4:
			table += [(addr + i, w) for i, w in enumerate(struct.unpack_from("<%dI" % count, program, p + 12)) if w]
	with open(sys.argv[3], "w") as fh:
		fh.write(translate_stock.RUNTIME.replace("translate_stock.py", "translate_hall.py"))
		fh.write("static float rough(float x) { int32_t i; memcpy(&i, &x, 4); i &= ~0x7fff; memcpy(&x, &i, 4); return x; }\n")
		fh.write("static const uint32_t table_data[][2] = {\n")
		fh.writelines("\t{ 0x%x, 0x%x },\n" % entry for entry in table)
		fh.write("};\n\n" + translate_stock.translate(ENTRY, code) + INTERFACE)
	print("translated %d instructions" % len(code))


if __name__ == "__main__":
	main()
