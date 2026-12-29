/*
 * check_bbd.c -- the synth's BBD code (translated by translate_bbd.py) against the prototype.
 *
 * Usage: check_bbd noise <blocks>   prints the same test as EmulateBbd.java, layer A
 *        check_bbd <level>          compares with new_effects.c and prints verdicts
 * The prototype source is included whole so its delay time can be set directly.
 */
#include <stdio.h>
#include <stdlib.h>
#include "new_effects.c"

void bbd_synth_init(void);
void bbd_synth_raw(float samples, float feedback);
void bbd_synth(const float *in, float *out);

static int seed = 12345;

static float noise(void)
{
	seed = (int)((unsigned)seed * 1103515245u + 12345u);
	return (seed >> 16) / 65536.0f;
}

/*
 * Feed both 0.5 s of noise, then silence; return their difference in dB.
 * The synth reads 2.5 samples early on purpose, so the prototype gets that too. With
 * `same_filter` it also gets the synth's straight-line filter table.
 */
static double difference(double seconds, int p2, int same_filter, double gain)
{
	float in[32], a[32], b[32];
	double error = 0, total = 0;
	new_init();
	bbd_synth_init();
	bbd2_params(seconds, p2);
	bbd.now = bbd.target = seconds * HALF_FS - 2.5f;
	bbd_synth_raw(seconds * FS, p2 / 128.0f);
	if (same_filter) {
		double k[2], at = bbd.now / 1024;
		for (int i = 0; i < 2; i++) {
			double cutoff = 3600 / sqrt(fmax(((int)at + i) * 1024 / HALF_FS, 0.08) / 0.3);
			k[i] = 1 - exp(-2 * M_PI * fmin(fmax(cutoff, 2300), 5200) / HALF_FS);
		}
		bbd.cutoff_k = k[0] + (at - (int)at) * (k[1] - k[0]);
	}
	for (int n = 0; n < 8 * 44100 / 16; n++) {
		for (int i = 0; i < 32; i++) {
			in[i] = n < 0.5 * 44100 / 16 ? noise() : 0;
		}
		bbd2_block(in, a);
		bbd_synth(in, b);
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
		bbd_synth_init();
		for (int b = 0; b < atoi(argv[2]); b++) {
			/* the same moving knobs as the emulator test */
			bbd_synth_raw(b / 100 % 4 == 3 ? 2646 : 3000 + b % 5 * 9000, b % 7 / 6.0f);
			for (int i = 0; i < 32; i++) {
				in[i] = noise();
			}
			bbd_synth(in, out);
			printf("OUT 0 %d", b);
			for (int i = 0; i < 32; i++) {
				printf(" %.9g", out[i]);
			}
			printf("\n");
		}
		return 0;
	}
	double gain = atof(argv[1]);
	static const double times[] = { 0.06, 0.12, 0.19, 0.3, 0.5, 0.9, 1.44 };
	int bad = 0;
	for (int t = 0; t < 7; t++) {
		for (int p2 = 0; p2 <= 127; p2 += 40) {
			double whole = difference(times[t], p2, 0, gain), rest = difference(times[t], p2, 1, gain);
			printf("time %.2f s feedback %3d: difference %.1f dB, %.1f dB with the same filter table\n", times[t], p2, whole, rest);
			bad += !(whole < -30 && rest < -45);
		}
	}
	return bad != 0;
}
