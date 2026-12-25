/* Compare an N-byte secret with a fixed guess.
 * Observables: loop count (a stand-in for time) and the yes/no result. */
#include <stdint.h>

#ifndef N
#define N 16
#endif

typedef struct { uint8_t b[N]; } lm_secret_t;
#define LM_OBS_BYTES 2

static unsigned ticks;

static int compare(const uint8_t *a, const uint8_t *b) {
#ifdef CONSTANT_TIME
    uint8_t diff = 0;
    for (int i = 0; i < N; i++) { ticks++; diff |= a[i] ^ b[i]; }
    return diff == 0;
#else
    for (int i = 0; i < N; i++) { ticks++; if (a[i] != b[i]) return 0; }
    return 1;
#endif
}

int lm_valid(const lm_secret_t *s) { (void)s; return 1; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) {
    uint8_t guess[N];
    for (int i = 0; i < N; i++) guess[i] = (uint8_t)(0x30 + i);
    ticks = 0;
    obs[1] = (uint8_t)compare(s->b, guess);
    obs[0] = (uint8_t)ticks;
}
