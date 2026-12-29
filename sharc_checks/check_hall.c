/*
 * check_hall.c -- the synth's hall code (translated by translate_hall.py) against the prototype.
 *
 * Usage: check_hall noise <blocks>   prints the same test as EmulateHall.java, layer A
 *        check_hall                  compares with new_effects.c and prints verdicts
 * The prototype source is included whole so its drift can be started at the same point.
 */
#include <stdio.h>
#include <stdlib.h>
#include "new_effects.c"

void hall_synth_init(void);
void hall_synth_params(int p1, int p2);
void hall_synth(const float *in, float *out);

static int seed = 12345;

static float noise(void)
{
	seed = (int)((unsigned)seed * 1103515245u + 12345u);
	return (seed >> 16) / 65536.0f;
}

static int same_maths;	/* 1 = give the prototype the synth's approximations */

/*
 * Give the prototype the synth's approximation of its settings: filter coefficients read
 * from a 57-entry table with straight lines between. The drift gets the same treatment in
 * difference(). What remains then can only be rounding or a real mistake.
 */
static void approximate_poles(int p1, int p2)
{
	double c = cos(2 * M_PI * 5000 / HALF_FS), seconds = 0.9 * pow(13, p1 / 255.0), table[57] = { 0 };
	for (int i = 1; i < 57; i++) {
		double w = exp(-i / 4.0), b = (1 - w * c) / (1 - w);
		table[i] = b - sqrt(b * b - 1);
	}
	for (int i = 0; i < LINES; i++) {
		double t = (line_length[i] + inner_length[i]) / HALF_FS;
		double u = 8 * 3 * log(10) * t / seconds * (1 / (0.18 + 0.5 * p2 / 127) - 1);
		int k = u;
		hall.pole[i] = table[k] + (u - k) * (table[k + 1] - table[k]);
	}
}

/*
 * Feed both versions 0.5 s of noise, then silence, and return their difference in dB.
 * The synth code runs its lines 8 samples ahead of the prototype, so the prototype's
 * drift is moved on by as much first.
 */
static double difference(int p1, int p2, double seconds, double gain)
{
	float in[32], a[32], b[32];
	double error = 0, total = 0;
	new_init();
	hall_synth_init();
	hall_params(p1, p2);
	hall_synth_params(p1, p2);
	double sine[LINES], cosine[LINES];
	for (int i = 0; i < LINES; i++) {
		sine[i] = sin(i * 2.4);
		cosine[i] = cos(i * 2.4);
	}
	if (same_maths) {
		approximate_poles(p1, p2);
	}
	for (int i = 0; i < LINES; i++) {
		double w = 2 * M_PI * (0.31 + 0.083 * i) / HALF_FS;
		hall.lfo_c[i] = cos(i * 2.4 - 8 * w);
		hall.lfo_s[i] = sin(i * 2.4 - 8 * w);
	}
	for (int n = 0; n < seconds * 44100 / 16; n++) {
		for (int i = 0; i < 32; i++) {
			in[i] = n < 0.5 * 44100 / 16 ? noise() : 0;
		}
		for (int i = 0; same_maths && n > 0 && i < LINES; i++) {
			/* the synth's oscillator: one step per block, a straight line in between; it runs a block ahead */
			double step = 2 * sin(4 * 2 * M_PI * (0.31 + 0.083 * i) / HALF_FS), before = sine[i];
			sine[i] += step * cosine[i];
			cosine[i] -= step * sine[i];
			hall.lfo_s[i] = before;
			hall.lfo_c[i] = hall.lfo_dc[i] = 1;
			hall.lfo_ds[i] = (sine[i] - before) / 8;
		}
		hall_block(in, a);
		hall_synth(in, b);
		for (int i = 0; i < 32; i++) {
			double d = b[i] / gain - a[i];
			error += d * d;
			total += a[i] * a[i];
		}
	}
	return 10 * log10(error / total);
}

int main(int argc, char **argv)
{
	float in[32], out[32];
	if (argc > 2) {
		hall_synth_init();
		for (int b = 0; b < atoi(argv[2]); b++) {
			/* the same moving knobs as the emulator test */
			hall_synth_params(0, 0);
			extern void hall_synth_raw(float decay, float tone);
			hall_synth_raw(b % 7 * 0.14f, b % 5 * 3175.0f);
			for (int i = 0; i < 32; i++) {
				in[i] = noise();
			}
			hall_synth(in, out);
			printf("OUT 0 %d", b);
			for (int i = 0; i < 32; i++) {
				printf(" %.9g", out[i]);
			}
			printf("\n");
		}
		return 0;
	}
	double gain = argc > 1 ? atof(argv[1]) : 1;
	int bad = 0;
	for (int p1 = 0; p1 <= 255; p1 += 51) {
		for (int p2 = 0; p2 <= 127; p2 += 127) {
			same_maths = 0;
			double whole = difference(p1, p2, 4, gain);
			same_maths = 1;
			double rest = difference(p1, p2, 4, gain);
			printf("decay %3d tone %3d: difference %.1f dB, %.1f dB with the same approximations\n", p1, p2, whole, rest);
			bad += !(whole < -38 && rest < -70);
		}
	}
	return bad != 0;
}
