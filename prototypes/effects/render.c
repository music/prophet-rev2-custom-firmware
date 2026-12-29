/*
 * render.c -- make the listening files: a dry sound through one stock or new effect.
 *
 * Usage: render make <pad|pluck|bass> out.raw
 *        render <dry|stock-reverb|hall|stock-bbd|bbd2> in.raw out.raw <knob 1> <knob 2> <mix 0-1> <tail s>
 * Knob 1 is reverb decay 0-255, or BBD delay time in ms. Files are raw 32-bit float stereo at
 * 44,100 Hz; make_examples.sh converts them. The effect is levelled to the same loudness as
 * the dry sound before mixing, so stock and new can be compared fairly.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "new_effects.h"
#include "stock_effects.h"

#define FS 44100

static float *load(const char *path, int *frames, int extra)
{
	FILE *f = fopen(path, "rb");
	if (!f) {
		perror(path);
		exit(1);
	}
	fseek(f, 0, SEEK_END);
	*frames = ftell(f) / 8;
	rewind(f);
	float *x = calloc(*frames + extra + 16, 8);
	if (fread(x, 8, *frames, f) != (size_t)*frames) {
		exit(1);
	}
	fclose(f);
	return x;
}

static void save(const char *path, const float *x, int frames)
{
	FILE *f = fopen(path, "wb");
	fwrite(x, 8, frames, f);
	fclose(f);
}

/*
 * A plain two-oscillator synth voice with a filter envelope, added into the buffer.
 * Stand-in for the Rev2 until dry recordings of it are available.
 */
static void note(float *out, int total, double start, double length, double midi, double cut0, double cut1,
	double sweep, double attack, double release, double level, double pan)
{
	double f = 440 * pow(2, (midi - 69) / 12), p1 = midi * 0.37, p2 = midi * 0.71;
	double s[4] = { 0, 0, 0, 0 };
	p1 -= floor(p1);
	p2 -= floor(p2);
	for (int i = start * FS; i < total && i < (start + length + release * 5) * FS; i++) {
		double t = i / (double)FS - start, x = 0;
		for (int o = 0; o < 2; o++) {
			double d = f * (o ? 1.0045 : 0.9965) / FS, *p = o ? &p2 : &p1;
			*p += d;
			*p -= floor(*p);
			double saw = 2 * *p - 1;	/* corner smoothing keeps the saw free of aliasing */
			if (*p < d) {
				double q = *p / d;
				saw -= q + q - q * q - 1;
			} else if (*p > 1 - d) {
				double q = (*p - 1) / d;
				saw -= q * q + q + q + 1;
			}
			x += 0.5 * saw;
		}
		double k = 1 - exp(-2 * M_PI * (cut1 + (cut0 - cut1) * exp(-t / sweep)) / FS);
		for (int n = 0; n < 4; n++) {
			s[n] += k * ((n ? s[n - 1] : x) - s[n]);
		}
		double env = 1 - exp(-t / attack);
		if (t > length) {
			env *= exp(-(t - length) / release);
		}
		out[2 * i] += s[3] * env * level * (1 - pan);
		out[2 * i + 1] += s[3] * env * level * (1 + pan);
	}
}

/*
 * The three built-in test sounds: slow chords, a sparse plucked line, a bass line.
 * Each leaves gaps, because gaps are where reverbs and delays show their character.
 */
static void make(const char *kind, const char *path)
{
	int total = 11 * FS;
	float *x = calloc(total + 16, 8);
	if (!strcmp(kind, "pad")) {
		static const int chords[3][5] = { { 45, 57, 64, 67, 72 }, { 41, 57, 60, 64, 69 }, { 48, 55, 62, 64, 71 } };
		for (int c = 0; c < 3; c++) {
			for (int n = 0; n < 5; n++) {
				note(x, total, 0.05 + c * 3.6, 2.4, chords[c][n], 500, 1700, 1.2, 0.45, 0.25, 0.22, (n - 2) * 0.2);
			}
		}
	} else if (!strcmp(kind, "pluck")) {
		static const int line[12] = { 69, 72, 76, 79, 76, 72, 67, 71, 74, 81, 76, 72 };
		for (int n = 0; n < 12; n++) {
			note(x, total, 0.05 + n * 0.5 + (n >= 6 ? 1.6 : 0), 0.07, line[n], 6500, 500, 0.09, 0.002, 0.09, 0.75, n & 1 ? 0.25 : -0.25);
		}
	} else {
		static const int line[9] = { 33, 33, 45, 40, 33, 36, 48, 43, 31 };
		for (int n = 0; n < 9; n++) {
			note(x, total, 0.05 + n * 0.62 + (n >= 5 ? 1.5 : 0), 0.22, line[n], 2400, 260, 0.13, 0.003, 0.06, 0.95, 0);
		}
	}
	save(path, x, total);
}

static double loudness(const float *x, int frames)
{
	double e = 0;
	for (int i = 0; i < 2 * frames; i++) {
		e += (double)x[i] * x[i];
	}
	return sqrt(e / (2.0 * frames));
}

int main(int argc, char **argv)
{
	if (argc == 4 && !strcmp(argv[1], "make")) {
		make(argv[2], argv[3]);
		return 0;
	}
	if (argc != 8) {
		fprintf(stderr, "see the comment at the top of render.c\n");
		return 1;
	}
	const char *kind = argv[1];
	double knob1 = atof(argv[4]), mix = atof(argv[6]);
	int knob2 = atoi(argv[5]), extra = atof(argv[7]) * FS, frames;
	float *dry = load(argv[2], &frames, extra);
	int total = (frames + extra) / 16 * 16;
	float *wet = calloc(total, 8);
	void (*fx)(const float *, float *) = NULL;
	stock_init();
	new_init();
	if (!strcmp(kind, "stock-reverb")) {
		stock_reverb_params(knob1, knob2);
		fx = stock_reverb;
	} else if (!strcmp(kind, "hall")) {
		hall_params(knob1, knob2);
		fx = hall_block;
	} else if (!strcmp(kind, "stock-bbd")) {
		stock_bbd_params(knob1 * FS / 1000, knob2);
		fx = stock_bbd;
	} else if (!strcmp(kind, "bbd2")) {
		bbd2_params(knob1 / 1000, knob2);
		fx = bbd2_block;
	} else if (strcmp(kind, "dry")) {
		return 1;
	}
	if (fx) {
		float in[32] = { 0 }, out[32];
		for (int b = 0; b < FS * 3 / 16; b++) {
			fx(in, out);	/* let knob smoothing settle before the sound starts */
		}
		for (int b = 0; b < total; b += 16) {
			for (int i = 0; i < 16; i++) {
				in[i] = dry[2 * (b + i)];
				in[16 + i] = dry[2 * (b + i) + 1];
			}
			fx(in, out);
			for (int i = 0; i < 16; i++) {
				wet[2 * (b + i)] = out[i];
				wet[2 * (b + i) + 1] = out[16 + i];
			}
		}
		double gain = loudness(dry, total) / loudness(wet, total);
		for (int i = 0; i < 2 * total; i++) {
			dry[i] = dry[i] * (1 - mix) + wet[i] * gain * mix;
		}
	}
	double target = 0.10 / loudness(dry, total), top = 0;
	for (int i = 0; i < 2 * total; i++) {
		top = fmax(top, fabs(dry[i]) * target);
	}
	if (top > 0.95) {
		target *= 0.95 / top;
		fprintf(stderr, "note: %s turned down %.1f dB to avoid clipping\n", argv[3], 20 * log10(top / 0.95));
	}
	for (int i = 0; i < 2 * total; i++) {
		dry[i] *= target;
	}
	save(argv[3], dry, total);
	return 0;
}
