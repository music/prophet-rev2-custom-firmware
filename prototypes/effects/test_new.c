/*
 * test_new.c -- objective checks on the new effects before anyone listens to them.
 * Looks for the faults that make audio code dangerous or ugly: runaway levels, a DC offset,
 * tails that never end, a decay that misses its setting, lopsided stereo, memory overuse.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include "new_effects.h"
#include "stock_effects.h"

#define SECONDS 14
static float left[44100 * SECONDS], right[44100 * SECONDS];
static int failures;

static void check(const char *what, int ok, double value)
{
	printf("%-4s %s (%.3f)\n", ok ? "ok" : "FAIL", what, value);
	failures += !ok;
}

/*
 * Feed `burst` seconds of noise, then silence, and keep the whole response.
 */
static void run(void (*fx)(const float *, float *), float burst, float level)
{
	float in[32], out[32];
	srand(1);
	for (int b = 0; b < 44100 * SECONDS / 16; b++) {
		for (int i = 0; i < 32; i++) {
			in[i] = b * 16 < burst * 44100 ? level * (rand() / (float)RAND_MAX * 2 - 1) : 0.0f;
		}
		fx(in, out);
		for (int i = 0; i < 16; i++) {
			left[b * 16 + i] = out[i];
			right[b * 16 + i] = out[16 + i];
		}
	}
}

static double energy(const float *x, double from, double to)
{
	double e = 1e-30;
	for (int i = from * 44100; i < (int)(to * 44100); i++) {
		e += x[i] * x[i];
	}
	return e / ((to - from) * 44100);
}

static double peak(double from)
{
	double p = 0;
	for (int i = from * 44100; i < 44100 * SECONDS; i++) {
		p = fmax(p, fmax(fabs(left[i]), fabs(right[i])));
	}
	return p;
}

/*
 * Decay time from the slope between two moments of the tail.
 */
static double fade(double a, double b)
{
	double drop = 10 * log10(energy(left, a, a + 0.2) / energy(left, b, b + 0.2));
	return 60 * (b - a) / drop;
}

int main(void)
{
	stock_init();
	for (int p = 0; p <= 255; p += 85) {
		stock_reverb_params(p, 63);
		run(stock_reverb, 0.3f, 0.3f);
		double stock = fade(0.6, 1.0);
		new_init();
		hall_params(p, 64);
		run(hall_block, 0.3f, 0.3f);
		double want = 0.9 * pow(13, p / 255.0);
		double got = fade(0.6, fmin(0.6 + want * 0.6, 8));
		printf("decay knob %3d: stock %.2f s, hall %.2f s (aim %.2f s)\n", p, stock, got, want);
		check("hall decay within 35% of its setting", fabs(got / want - 1) < 0.35, got / want);
		check("hall stereo balance within 1 dB", fabs(10 * log10(energy(left, 0.3, 1) / energy(right, 0.3, 1))) < 1,
			10 * log10(energy(left, 0.3, 1) / energy(right, 0.3, 1)));
	}
	check("hall memory fits in 32768 words", hall_memory_used() <= EFFECT_MEMORY, hall_memory_used());
	run(hall_block, 10.0f, 1.0f);
	check("hall survives 10 s of full-level noise at maximum decay", isfinite(peak(0)) && peak(0) < 20, peak(0));
	double cross = 0;
	for (int i = 44100; i < 44100 * 9; i++) {
		cross += left[i] * right[i];
	}
	cross /= 44100 * 8 * sqrt(energy(left, 1, 9) * energy(right, 1, 9));
	check("hall sides are independent", fabs(cross) < 0.3, cross);

	for (int p = 0; p <= 127; p += 32) {
		new_init();
		bbd2_params(0.35f, p);
		run(bbd2_block, 0.2f, 0.5f);
		double repeat = 10 * log10(energy(left, 0.70, 0.90) / energy(left, 0.35, 0.55));
		printf("feedback knob %3d: each repeat %.1f dB\n", p, repeat);
	}
	new_init();
	bbd2_params(0.35f, 127);
	run(bbd2_block, 0.2f, 1.0f);
	check("BBD at full feedback keeps going but stays bounded", peak(12) > 0.1 && peak(0) < 2, peak(12));
	double dc = 0;
	for (int i = 44100 * 12; i < 44100 * 14; i++) {
		dc += left[i] / (44100.0 * 2);
	}
	check("BBD has no DC offset", fabs(dc) < 0.002, dc);
	new_init();
	bbd2_params(0.35f, 64);
	run(bbd2_block, 0.2f, 0.5f);
	check("BBD falls silent", peak(12) < 1e-4, peak(12));
	return failures != 0;
}
