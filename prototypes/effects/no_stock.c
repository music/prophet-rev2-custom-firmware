/*
 * no_stock.c -- silent stand-ins for the stock effects.
 *
 * Lets the prototypes be built without the official firmware. The real thing is generated
 * from it by sharc_checks/run_checks.sh and must not be shared.
 */
#include <string.h>
#include "stock_effects.h"

void stock_init(void) {}
void stock_reverb_params(int p1, int p2) {}
void stock_reverb(const float *in, float *out) { memset(out, 0, 32 * sizeof(float)); }
void stock_bbd_params(float delay_samples, int p2) {}
void stock_bbd(const float *in, float *out) { memset(out, 0, 32 * sizeof(float)); }
