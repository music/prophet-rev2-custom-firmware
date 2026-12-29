/*
 * measure_hall.c -- levels and safety of the synth's hall code, beside the stock reverb's code.
 *
 * Usage: measure_hall <dry stereo raw file> ...
 * Prints the loudness of both at full wet for the same knobs (the basis of LEVEL in
 * rev2fw/hall_reverb.py), then checks for runaway levels, lasting noise, clicks from moving
 * knobs and drift that grows over days.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stock_effects.h"

void hall_synth_init(void);
void hall_synth_params(int p1, int p2);
void hall_synth_raw(float decay, float tone);
void hall_synth(const float *in, float *out);

static int failures;

static void check(const char *what, int ok, double value)
{
	printf("%-4s %s (%.4g)\n", ok ? "ok" : "FAIL", what, value);
	failures += !ok;
}

/*
 * Loudness and peak of one effect over one sound plus three seconds of tail.
 */
static void level(void (*fx)(const float *, float *), const float *x, int frames, double *rms, double *peak)
{
	float in[32], out[32];
	double e = 0;
	*peak = 0;
	for (int n = 0; n < frames + 3 * 44100; n += 16) {
		for (int i = 0; i < 16; i++) {
			in[i] = n + i < frames ? x[2 * (n + i)] : 0;
			in[16 + i] = n + i < frames ? x[2 * (n + i) + 1] : 0;
		}
		fx(in, out);
		for (int i = 0; i < 32; i++) {
			e += out[i] * out[i];
			*peak = fmax(*peak, fabs(out[i]));
		}
	}
	*rms = 10 * log10(e / (2.0 * frames));
}

/*
 * Largest jump of the slope between neighbouring output samples, for a slow sine input.
 * A click is a sudden change that a 220 Hz tone cannot contain.
 */
static double roughness(int moving)
{
	float in[32], out[32], a = 0, b = 0;
	double worst = 0;
	hall_synth_init();
	for (int n = 0; n < 44100 * 6 / 16; n++) {
		for (int i = 0; i < 16; i++) {
			in[i] = in[16 + i] = 0.3 * sin(2 * M_PI * 220 * (n * 16 + i) / 44100.0);
		}
		double t = n * 16 / 44100.0, lfo = moving ? sin(2 * M_PI * 5 * t) : 0;
		hall_synth_raw(0.45 + 0.38 * lfo, 6300 + 6000 * lfo);
		hall_synth(in, out);
		for (int i = 0; i < 16; i++) {
			if (t > 2) {
				worst = fmax(worst, fabs(out[i] - 2 * b + a));
			}
			a = b;
			b = out[i];
		}
	}
	return worst;
}

int main(int argc, char **argv)
{
	double sum = 0;
	int count = 0;
	for (int f = 1; f < argc; f++) {
		FILE *file = fopen(argv[f], "rb");
		fseek(file, 0, SEEK_END);
		int frames = ftell(file) / 8;
		rewind(file);
		float *x = calloc(frames, 8);
		if (fread(x, 8, frames, file) != (size_t)frames) {
			return 1;
		}
		fclose(file);
		for (int p1 = 40; p1 <= 250; p1 += 70) {
			double a, b, pa, pb;
			stock_init();
			stock_reverb_params(p1, 63);
			level(stock_reverb, x, frames, &a, &pa);
			hall_synth_init();
			hall_synth_params(p1, 64);
			level(hall_synth, x, frames, &b, &pb);
			printf("%s decay %3d: stock %.1f dB peak %.2f, hall %.1f dB peak %.2f, hall louder by %.1f dB\n",
				strrchr(argv[f], '/') + 1, p1, a, pa, b, pb, b - a);
			sum += b - a;
			count++;
		}
		free(x);
	}
	printf("average: hall louder by %.2f dB\n", sum / count);

	float in[32], out[32];
	double peak = 0, tail = 0;
	hall_synth_init();
	hall_synth_params(255, 127);
	for (int n = 0; n < 44100 * 120 / 16; n++) {
		for (int i = 0; i < 32; i++) {
			in[i] = n < 44100 * 30 / 16 ? rand() / (float)RAND_MAX * 2 - 1 : 0;
		}
		hall_synth(in, out);
		for (int i = 0; i < 32; i++) {
			peak = fmax(peak, fabs(out[i]));
			tail = n > 44100 * 100 / 16 ? fmax(tail, fabs(out[i])) : 0;
		}
	}
	check("30 s of full-level noise at longest decay stays bounded", isfinite(peak) && peak < 20, peak);
	check("70 s later it is silent", tail < 1e-6, tail);
	double still = roughness(0), moving = roughness(1);
	check("no clicks with both knobs swept 5 times a second", moving < 3 * still, moving / still);
	double worst = 0;
	for (int i = 0; i < 8; i++) {
		float step = 2 * sin(4 * 2 * M_PI * (0.31 + 0.083 * i) / 22050), s = sin(i * 2.4), c = cos(i * 2.4);
		float top = 0;
		for (long n = 0; n < 1000000000L; n++) {
			float up = c * step;
			s = s + up;
			float down = s * step;
			c = c - down;
			if (n > 999000000L - 20000) {
				top = fmaxf(top, fabsf(s));
			}
		}
		worst = fmax(worst, top);
	}
	check("drift size after four days without a break (1 = unchanged)", worst < 1.01 && worst > 0.9, worst);
	return failures != 0;
}
