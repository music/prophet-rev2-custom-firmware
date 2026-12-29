/*
 * The Rev2's stock reverb and BBD delay, layer A, translated from the synth's own code.
 * Blocks are 16 samples of left followed by 16 of right, at 44,100 Hz, fully wet.
 */
#ifndef STOCK_EFFECTS_H
#define STOCK_EFFECTS_H

void stock_init(void);
void stock_reverb_params(int p1, int p2);	/* the two knobs: decay 0-255, tone 0-127 */
void stock_reverb(const float *in, float *out);
void stock_bbd_params(float delay_samples, int p2);	/* 8192-65536 samples; feedback 0-127 */
void stock_bbd(const float *in, float *out);

#endif
