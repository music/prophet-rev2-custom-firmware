/*
 * measure_bbd.c -- level, timing and safety of the synth's BBD code, beside the stock BBD's code.
 *
 * Usage: measure_bbd <dry stereo raw file> ...
 * Prints the loudness of both at full wet for the same knobs (the basis of LEVEL in
 * rev2fw/bbd_delay.py), then checks that every clock-synced echo lands on the beat and looks
 * for runaway levels, lasting noise and clicks from moving knobs.
 */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "stock_effects.h"

void bbd_synth_init(void);
void bbd_synth_raw(float samples, float feedback);
void bbd_synth(const float *in, float *out);

static int failures;

static void check(const char *what, int ok, double value)
{
	printf("%-4s %s (%.4g)\n", ok ? "ok" : "FAIL", what, value);
	failures += !ok;
}

/*
 * Loudness and peak of one effect over one sound plus four seconds of repeats.
 */
static void level(void (*fx)(const float *, float *), const float *x, int frames, double *rms, double *peak)
{
	float in[32], out[32];
	double e = 0;
	*peak = 0;
	for (int n = 0; n < frames + 4 * 44100; n += 16) {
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
 * How late the first echo of a short burst is on each side, and the second after the first, in ms.
 * The time of a burst is the centre of its energy.
 */
static void echo(double samples, double late[2], double *spacing)
{
	float in[32], out[32];
	double sum[2][2] = { { 0 } }, at[2][2] = { { 0 } };
	int width = 600, start = 44100;		/* a second in, so the drift is under way */
	bbd_synth_init();
	bbd_synth_raw(samples, 0.6f);
	for (int n = 0; n < start + 2.5 * samples; n += 16) {
		for (int i = 0; i < 16; i++) {
			int t = n + i - start;
			double w = t > 0 && t < width ? 0.5 - 0.5 * cos(2 * M_PI * t / width) : 0;
			in[i] = in[16 + i] = 0.4 * w * sin(2 * M_PI * 700 * t / 44100);
		}
		bbd_synth(in, out);
		for (int i = 0; i < 32; i++) {
			double t = n + i % 16 - start - width / 2;
			int k = (int)(t / samples + 0.5) - 1;
			if ((k == 0 || k == 1) && fabs(t - (k + 1) * samples) < 900) {
				double e = out[i] * out[i];
				sum[i / 16][k] += e;
				at[i / 16][k] += e * t;
			}
		}
	}
	for (int s = 0; s < 2; s++) {
		late[s] = (at[s][0] / sum[s][0] - samples) / 44.1;
	}
	*spacing = (at[0][1] / sum[0][1] - at[0][0] / sum[0][0] - samples) / 44.1;
}

/*
 * Largest jump of the slope between neighbouring output samples, for a slow sine input.
 * A click is a sudden change that a 220 Hz tone cannot contain.
 */
static double roughness(int moving)
{
	float in[32], out[32], a = 0, b = 0;
	double worst = 0;
	bbd_synth_init();
	for (int n = 0; n < 44100 * 6 / 16; n++) {
		for (int i = 0; i < 16; i++) {
			in[i] = in[16 + i] = 0.3 * sin(2 * M_PI * 220 * (n * 16 + i) / 44100.0);
		}
		double t = n * 16 / 44100.0, lfo = moving ? sin(2 * M_PI * 5 * t) : 0;
		bbd_synth_raw(16000 + 300 * lfo, 0.4 + 0.35 * lfo);
		bbd_synth(in, out);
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

/*
 * 10 s of full-level noise at one feedback setting with the delay time jumping about, then 50 s
 * of nothing in; returns the highest peak, and the level left at the end.
 */
static double endurance(float feedback, double *left)
{
	float in[32], out[32];
	double peak = 0;
	*left = 0;
	bbd_synth_init();
	for (int n = 0; n < 44100 * 60 / 16; n++) {
		int busy = n < 44100 * 10 / 16;
		bbd_synth_raw(busy && n / 700 % 2 ? 65536 : 9000, feedback);
		for (int i = 0; i < 32; i++) {
			in[i] = busy ? rand() / (float)RAND_MAX * 2 - 1 : 0;
		}
		bbd_synth(in, out);
		for (int i = 0; i < 32; i++) {
			peak = fmax(peak, isfinite(out[i]) ? fabs(out[i]) : 1e9);
			if (n > 44100 * 58 / 16) {
				*left = fmax(*left, fabs(out[i]));
			}
		}
	}
	return peak;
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
		for (int p2 = 0; p2 <= 64; p2 += 32) {
			for (int samples = 12000; samples <= 40000; samples += 28000) {
				double a, b, pa, pb;
				stock_init();
				stock_bbd_params(samples, p2);
				level(stock_bbd, x, frames, &a, &pa);
				bbd_synth_init();
				bbd_synth_raw(samples, p2 / 128.0f);
				level(bbd_synth, x, frames, &b, &pb);
				printf("%s feedback %2d time %5d: stock %.1f dB peak %.2f, new %.1f dB peak %.2f, new louder by %.1f dB\n",
					strrchr(argv[f], '/') + 1, p2, samples, a, pa, b, pb, b - a);
				sum += b - a;
				count++;
			}
		}
		free(x);
	}
	check("average loudness against stock, dB", fabs(sum / count) < 0.5, sum / count);

	/* 16th, dotted 16th, 8th triplet, 8th, dotted 8th, quarter triplet, quarter, dotted, half, dotted, whole */
	static const double beats[] = { 0.25, 0.375, 1 / 3.0, 0.5, 0.75, 2 / 3.0, 1, 1.5, 2, 3, 4 };
	double worst = 0, apart = 0, loose = 0, mean = 0;
	int synced = 0;
	for (int d = 0; d < 11; d++) {
		for (int bpm = 30; bpm <= 250; bpm++) {
			double samples = 2646000.0 / bpm * beats[d], late[2], spacing;
			while (samples > 65536) {
				samples /= 2;		/* as stock does */
			}
			echo(samples, late, &spacing);
			worst = fmax(worst, fmax(fabs(late[0]), fabs(late[1])));
			apart = fmax(apart, fabs(late[0] - late[1]));
			loose = fmax(loose, fabs(spacing));
			mean += (late[0] + late[1]) / 2;
			synced++;
		}
	}
	printf("%d synced settings; echoes on average %.2f ms late\n", synced, mean / synced);
	check("furthest any first echo is from its beat, ms", worst < 1.6, worst);
	check("furthest left and right are apart, ms", apart < 1.6, apart);
	check("largest error between first and second echo, ms", loose < 1.6, loose);

	double left, peak = endurance(1, &left);
	check("full feedback, full-level noise: stays bounded", peak < 4, peak);
	check("and keeps singing at a safe level", left < 1.5 && left > 0.01, left);
	peak = endurance(0.75f, &left);
	check("feedback 3/4: silent 48 s later", left < 1e-5, left);
	double still = roughness(0), moving = roughness(1);
	check("no clicks with time and feedback swept 5 times a second", moving < 3 * still, moving / still);
	return failures != 0;
}
