/*
 * new_effects.c -- a hall reverb and a warm BBD delay, as plain C.
 *
 * Written the way they would have to run on the synth: one delay memory of 32,768 words
 * per layer, blocks of 16 samples, no libraries in the audio path beyond simple
 * arithmetic. Both work at half the sample rate, which doubles the time the memory
 * holds and halves the processing. Knob changes may use slower maths, as in stock.
 */
#include <math.h>
#include <string.h>
#include "new_effects.h"

#define FS 44100.0f
#define HALF_FS 22050.0f
#define LINES 8
#define TAPS 8
#define PI 3.14159265f

/* ------------------------------------------------------------ half-rate conversion */

#define HB 5			/* non-zero coefficient pairs of the half-band filter */
#define HB_LENGTH (4 * HB)	/* history needed on either side */

static float half_band[HB];

typedef struct {
	float down[HB_LENGTH];	/* recent full-rate input */
	float up[2 * HB];	/* recent half-rate output */
} resampler_t;

/*
 * Design the half-band filter: a windowed sinc whose even taps are all zero.
 * Half of the multiplications vanish, which is what makes half-rate processing cheap.
 */
static void design_half_band(void)
{
	float sum = 0.0f;
	for (int k = 0; k < HB; k++) {
		float n = 2 * k + 1;
		float w = 0.54f + 0.46f * cosf(PI * n / (2 * HB + 1));
		half_band[k] = sinf(PI * n / 2) / (PI * n) * w;
		sum += 2 * half_band[k];
	}
	for (int k = 0; k < HB; k++) {
		half_band[k] *= 0.5f / sum;
	}
}

/*
 * 16 full-rate samples in, 8 half-rate samples out.
 * Removes what lies above the new range first, so it cannot fold back as noise.
 */
static void halve(resampler_t *s, const float *in, float *out)
{
	float x[HB_LENGTH + 16];
	memcpy(x, s->down, sizeof s->down);
	memcpy(x + HB_LENGTH, in, 16 * sizeof(float));
	for (int i = 0; i < 8; i++) {
		const float *c = x + HB_LENGTH + 2 * i - (2 * HB - 1);
		float y = 0.5f * c[0];
		for (int k = 0; k < HB; k++) {
			y += half_band[k] * (c[2 * k + 1] + c[-(2 * k + 1)]);
		}
		out[i] = y;
	}
	memcpy(s->down, x + 16, sizeof s->down);
}

/*
 * 8 half-rate samples in, 16 full-rate samples out.
 * Every other output is an input sample passed straight through.
 */
static void twice(resampler_t *s, const float *in, float *out)
{
	float x[2 * HB + 8];
	memcpy(x, s->up, sizeof s->up);
	memcpy(x + 2 * HB, in, 8 * sizeof(float));
	for (int i = 0; i < 8; i++) {
		const float *c = x + HB + i;
		float y = 0.0f;
		for (int k = 0; k < HB; k++) {
			y += half_band[k] * (c[k + 1] + c[-k]);
		}
		out[2 * i] = c[0];
		out[2 * i + 1] = 2.0f * y;
	}
	memcpy(s->up, x + 8, sizeof s->up);
}

/* ------------------------------------------------------------------- shared delay memory */

typedef struct {
	int base, length, pos;
} line_t;

static float hall_memory[EFFECT_MEMORY], bbd_memory[EFFECT_MEMORY];
static int hall_used;

/*
 * Reserve part of the hall's memory for one delay line.
 * Keeps an honest count, so the prototype cannot quietly outgrow the synth.
 */
static line_t reserve(int length)
{
	line_t l = { hall_used, length, 0 };
	hall_used += length;
	return l;
}

static float tap(const line_t *l, int delay)
{
	int p = l->pos - delay;
	return hall_memory[l->base + (p < 0 ? p + l->length : p)];
}

static void push(line_t *l, float x)
{
	hall_memory[l->base + l->pos] = x;
	if (++l->pos == l->length) {
		l->pos = 0;
	}
}

/*
 * One smearing stage: spreads a sound in time without colouring it.
 * Chains of these turn separate echoes into a wash.
 */
static float allpass(line_t *l, float x, float g)
{
	float d = tap(l, l->length);
	float w = x - g * d;
	push(l, w);
	return d + g * w;
}

/* ------------------------------------------------------------------------------- hall */

/* Delay lengths at 22,050 Hz. Mostly primes, so echoes do not line up into a pitch. */
static const int line_length[LINES] = { 1481, 1733, 1987, 2243, 2549, 2837, 3121, 3449 };
static const int inner_length[LINES] = { 331, 383, 439, 491, 563, 617, 677, 743 };
static const int smear_length[2][3] = { { 113, 241, 397 }, { 131, 263, 421 } };
/* Early reflections in ms after the direct sound, and their strengths; the sides differ. */
static const float early_ms[2][TAPS] = {
	{ 19.1f, 27.3f, 34.9f, 43.7f, 52.1f, 61.3f, 73.9f, 88.7f },
	{ 21.7f, 29.9f, 37.3f, 46.1f, 55.7f, 65.9f, 77.3f, 92.9f } };
static const float early_gain[TAPS] = { 0.62f, -0.55f, 0.50f, 0.44f, -0.39f, 0.34f, -0.29f, 0.24f };
#define PREDELAY_MS 32.0f
#define EARLY_LINE 2100		/* covers the last reflection */
#define DEPTH 9.0f		/* how far the delays drift, in half-rate samples */

static struct {
	line_t early[2], smear[2][3], line[LINES], inner[LINES];
	resampler_t in[2], out[2];
	int early_at[2][TAPS], predelay;
	float lfo_c[LINES], lfo_s[LINES], lfo_dc[LINES], lfo_ds[LINES];
	float gain[LINES], pole[LINES], state[LINES];
	float low_cut[2], tone[2], tone_k;
} hall;

int hall_memory_used(void)
{
	return hall_used;
}

/*
 * Set decay and tone from the two stock knobs.
 * Each delay gets the loss that makes every path fade at the same rate, with highs fading
 * faster than lows, as air and seats do in a real hall.
 */
void hall_params(int p1, int p2)
{
	float seconds = 0.9f * powf(13.0f, p1 / 255.0f);		/* 0.9 s to 11.7 s */
	float high = seconds * (0.18f + 0.50f * p2 / 127.0f);		/* fade time at 5 kHz */
	float c = cosf(2 * PI * 5000.0f / HALF_FS);
	for (int i = 0; i < LINES; i++) {
		float t = (line_length[i] + inner_length[i]) / HALF_FS;
		float low_gain = powf(10.0f, -3.0f * t / seconds);
		float ratio = powf(10.0f, -3.0f * t / high) / low_gain;
		float r2 = ratio * ratio;
		/* One-pole filter with gain 1 at 0 Hz and `ratio` at 5 kHz. */
		float b = (1 - r2 * c) / (1 - r2);
		hall.pole[i] = b - sqrtf(b * b - 1);
		hall.gain[i] = low_gain;
	}
	float cutoff = 3000.0f * powf(3.2f, p2 / 127.0f);		/* 3 kHz to 9.6 kHz */
	hall.tone_k = 1 - expf(-2 * PI * cutoff / HALF_FS);
}

/*
 * Lay out the hall's memory and start the slow drift of each delay at a different point.
 * Separate rates keep the tail moving without an audible repeating wobble.
 */
static void hall_init(void)
{
	memset(&hall, 0, sizeof hall);
	memset(hall_memory, 0, sizeof hall_memory);
	hall_used = 0;
	for (int s = 0; s < 2; s++) {
		hall.early[s] = reserve(EARLY_LINE);
		for (int k = 0; k < 3; k++) {
			hall.smear[s][k] = reserve(smear_length[s][k]);
		}
		for (int k = 0; k < TAPS; k++) {
			hall.early_at[s][k] = (int)(early_ms[s][k] * HALF_FS / 1000);
		}
	}
	hall.predelay = (int)(PREDELAY_MS * HALF_FS / 1000);
	for (int i = 0; i < LINES; i++) {
		hall.line[i] = reserve(line_length[i] + (int)DEPTH + 2);
		hall.inner[i] = reserve(inner_length[i]);
		float w = 2 * PI * (0.31f + 0.083f * i) / HALF_FS;
		hall.lfo_c[i] = cosf(i * 2.4f);
		hall.lfo_s[i] = sinf(i * 2.4f);
		hall.lfo_dc[i] = cosf(w);
		hall.lfo_ds[i] = sinf(w);
	}
	hall_params(128, 64);
}

/*
 * One half-rate stereo sample of the hall.
 * Early reflections, then smearing, then eight delays that all feed each other.
 */
static void hall_step(float *left, float *right)
{
	float in[2] = { *left, *right }, early[2], feed[2], v[LINES];
	for (int s = 0; s < 2; s++) {
		/* Remove rumble: it would build up in the tail. */
		hall.low_cut[s] += 0.0157f * (in[s] - hall.low_cut[s]);
		push(&hall.early[s], in[s] - hall.low_cut[s]);
	}
	for (int s = 0; s < 2; s++) {
		float sum = 0.0f;
		for (int k = 0; k < TAPS; k++) {
			/* Later reflections cross to the other side. */
			sum += early_gain[k] * tap(&hall.early[k & 1 ? 1 - s : s], hall.early_at[s][k]);
		}
		early[s] = sum;
		float x = tap(&hall.early[s], hall.predelay);
		for (int k = 0; k < 3; k++) {
			x = allpass(&hall.smear[s][k], x, 0.62f);
		}
		feed[s] = x;
	}
	for (int i = 0; i < LINES; i++) {
		float c = hall.lfo_c[i], s = hall.lfo_s[i];
		hall.lfo_c[i] = c * hall.lfo_dc[i] - s * hall.lfo_ds[i];
		hall.lfo_s[i] = s * hall.lfo_dc[i] + c * hall.lfo_ds[i];
		float back = line_length[i] - DEPTH * 0.5f + DEPTH * 0.5f * s;
		int whole = (int)back;
		float a = tap(&hall.line[i], whole), b = tap(&hall.line[i], whole + 1);
		float x = allpass(&hall.inner[i], a + (back - whole) * (b - a), 0.5f);
		hall.state[i] = x + hall.pole[i] * (hall.state[i] - x);
		v[i] = hall.state[i] * hall.gain[i];
	}
	*left = v[0] - v[2] + v[4] - v[6] + 0.6f * (v[1] - v[5]);
	*right = v[1] - v[3] + v[5] - v[7] + 0.6f * (v[2] - v[6]);
	/* Mix all eight equally without gaining or losing energy (fast Hadamard). */
	for (int span = 1; span < LINES; span *= 2) {
		for (int i = 0; i < LINES; i++) {
			if (!(i & span)) {
				float a = v[i], b = v[i + span];
				v[i] = a + b;
				v[i + span] = a - b;
			}
		}
	}
	for (int i = 0; i < LINES; i++) {
		push(&hall.line[i], 0.35355339f * v[i] + 0.5f * feed[i & 1] * (i & 2 ? -1 : 1));
	}
	hall.tone[0] += hall.tone_k * (0.45f * early[0] + 0.5f * *left - hall.tone[0]);
	hall.tone[1] += hall.tone_k * (0.45f * early[1] + 0.5f * *right - hall.tone[1]);
	*left = hall.tone[0];
	*right = hall.tone[1];
}

void hall_block(const float *in, float *out)
{
	float half[2][8];
	halve(&hall.in[0], in, half[0]);
	halve(&hall.in[1], in + 16, half[1]);
	for (int i = 0; i < 8; i++) {
		hall_step(&half[0][i], &half[1][i]);
	}
	twice(&hall.out[0], half[0], out);
	twice(&hall.out[1], half[1], out + 16);
}

/* -------------------------------------------------------------------------- BBD delay */

typedef struct {
	float a, b;
} pole2_t;

static struct {
	resampler_t in, out[2];
	int pos;
	float now, target, feedback, cutoff_k;
	pole2_t before, after[2];
	float press, release[2], low[2], back;
	float slow_c, slow_s, drift, drift_to;
	unsigned seed;
	int drift_wait;
} bbd;

/*
 * Two one-pole low-passes in a row: a gentle, rounded loss of highs.
 * Used before and after the delay, as in the analog circuit.
 */
static float soften(pole2_t *s, float x, float k)
{
	s->a += k * (x - s->a);
	s->b += k * (s->a - s->b);
	return s->b;
}

/*
 * Gentle, slightly lopsided saturation: thickens loud signals instead of clipping them.
 * The lopsidedness adds the even harmonics that read as warmth.
 */
static float warm(float x)
{
	x += 0.08f * x * x;
	x = x > 2.4f ? 2.4f : x < -2.4f ? -2.4f : x;
	float q = x * x;
	return x * (27.0f + q) / (27.0f + 9.0f * q);
}

/*
 * Set delay time and repeats.
 * Highs are tied to the time, because a longer delay on a real chip means a slower clock.
 */
void bbd2_params(float delay_seconds, int p2)
{
	bbd.target = fminf(delay_seconds, 1.45f) * HALF_FS;
	bbd.feedback = 1.22f * p2 / 127.0f;	/* near the top the repeats sustain themselves */
	float cutoff = 3600.0f / sqrtf(fmaxf(delay_seconds, 0.08f) / 0.3f);
	cutoff = fminf(fmaxf(cutoff, 2300.0f), 5200.0f);
	bbd.cutoff_k = 1 - expf(-2 * PI * cutoff / HALF_FS);
}

/*
 * One half-rate sample: squeeze, soften, saturate and store; then read back twice.
 * The two read points drift differently, which spreads the repeats across the stereo field.
 */
static void bbd2_step(float in, float *left, float *right)
{
	bbd.now += 0.0006f * (bbd.target - bbd.now);	/* turning the time knob bends the pitch */
	/* Squeeze: the level is halved in dB on the way in and restored on the way out. */
	float x = in + bbd.feedback * bbd.back;
	x /= bbd.press;
	x = warm(soften(&bbd.before, x, bbd.cutoff_k));
	bbd.press += 0.004f * (fabsf(x) * 1.4f + 0.02f - bbd.press);
	bbd_memory[bbd.pos] = x;
	/* Drift: a slow sine plus a slower random wander. */
	float c = bbd.slow_c, s = bbd.slow_s;
	const float w = 2 * PI * 0.47f / HALF_FS;
	bbd.slow_c = c - w * s;
	bbd.slow_s = s + w * bbd.slow_c;
	if (--bbd.drift_wait <= 0) {
		bbd.drift_wait = 6000;
		bbd.seed = bbd.seed * 196314165u + 907633515u;
		bbd.drift_to = (int)bbd.seed / 2147483648.0f;
	}
	bbd.drift += 0.00015f * (bbd.drift_to - bbd.drift);
	float *out[2] = { left, right };
	for (int side = 0; side < 2; side++) {
		float wobble = side ? 0.9f * bbd.slow_c - 0.6f * bbd.drift : 0.9f * bbd.slow_s + 0.6f * bbd.drift;
		float back = bbd.now + 12.0f * wobble;	/* up to about 0.8 ms */
		int whole = (int)back;
		float a = bbd_memory[(bbd.pos - whole) & (EFFECT_MEMORY - 1)];
		float b = bbd_memory[(bbd.pos - whole - 1) & (EFFECT_MEMORY - 1)];
		float y = a + (back - whole) * (b - a);
		float level = bbd.release[side];
		bbd.release[side] += 0.004f * (fabsf(y) * 1.4f + 0.02f - level);
		y = soften(&bbd.after[side], y * level, bbd.cutoff_k * 1.25f);
		bbd.low[side] += 0.0214f * (y - bbd.low[side]);	/* 75 Hz: keeps repeats from turning to mud */
		*out[side] = y - bbd.low[side];
	}
	bbd.back = *left;	/* one side only: the two drift apart, so their average would cancel */
	bbd.pos = (bbd.pos + 1) & (EFFECT_MEMORY - 1);
}

void bbd2_block(const float *in, float *out)
{
	float mono[16], half[8], side[2][8];
	for (int i = 0; i < 16; i++) {
		mono[i] = 0.5f * (in[i] + in[16 + i]);
	}
	halve(&bbd.in, mono, half);
	for (int i = 0; i < 8; i++) {
		bbd2_step(half[i], &side[0][i], &side[1][i]);
	}
	twice(&bbd.out[0], side[0], out);
	twice(&bbd.out[1], side[1], out + 16);
}

void new_init(void)
{
	design_half_band();
	hall_init();
	memset(&bbd, 0, sizeof bbd);
	memset(bbd_memory, 0, sizeof bbd_memory);
	bbd.press = bbd.release[0] = bbd.release[1] = 0.02f;
	bbd.slow_c = 1.0f;
	bbd.seed = 1;
	bbd2_params(0.35f, 64);
	bbd.now = bbd.target;
}
