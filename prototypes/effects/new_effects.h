/*
 * Prototype replacements for the Rev2's reverb and BBD delay.
 * Same calling pattern as stock_effects.h: 16 left samples, then 16 right, 44,100 Hz, fully wet.
 */
#ifndef NEW_EFFECTS_H
#define NEW_EFFECTS_H

#define EFFECT_MEMORY 32768	/* words of delay memory the synth gives each layer */

void new_init(void);
int hall_memory_used(void);
void hall_params(int p1, int p2);	/* decay 0-255, tone 0-127: the stock knobs */
void hall_block(const float *in, float *out);
void bbd2_params(float delay_seconds, int p2);	/* up to 1.45 s; feedback 0-127 */
void bbd2_block(const float *in, float *out);

#endif
