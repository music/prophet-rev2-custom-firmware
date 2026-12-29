#!/usr/bin/env python3
"""
translate_bbd.py -- turn the built SHARC BBD delay back into C.

The counterpart of translate_hall.py, which does the work: same purpose, other entry
point, other interface.

Usage: python3 translate_bbd.py <bbd .ldr> <output of EmulateBbd.java> <output.c>
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import translate_hall


INTERFACE = """
/*
 * Start as the synth does: tables loaded, all variables and the delay memory cleared.
 */
void bbd_synth_init(void)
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
 * Delay time in full-rate samples and feedback 0 to 1, as the stock handlers leave them.
 */
void bbd_synth_raw(float samples, float feedback)
{
	memcpy(&dm[0xb2f00], &samples, 4);
	memcpy(&dm[0xb2926], &feedback, 4);
}

/*
 * One block of 16 left and 16 right samples through the synth's instructions.
 */
void bbd_synth(const float *in, float *out)
{
	memcpy(&dm[0xb3bb2], in, 32 * sizeof(float));
	ix[6] = 0xbd000;
	ix[7] = 0xbcf00;
	r[4].i = 0;
	r[8].i = 0xb3bb2;
	r[12].i = 0xb3bf2;
	bbd_();
	memcpy(out, &dm[0xb3bf2], 32 * sizeof(float));
}
"""


if __name__ == "__main__":
	translate_hall.ENTRY, translate_hall.INTERFACE = 0x12CB40, INTERFACE
	translate_hall.main()
