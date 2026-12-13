/* Mask a card number and show only the last SHOWN digits.
 * Observable: the output text. */
#include <stdint.h>

#ifndef DIGITS
#define DIGITS 16
#define SHOWN 4
#define LIMIT 10000000000000000ULL
typedef uint64_t lm_secret_t;
#else
typedef uint16_t lm_secret_t;
#endif

static void mask_number(uint64_t number, uint8_t *out) {
    for (int i = DIGITS - 1; i >= 0; i--) {
        out[i] = (i >= DIGITS - SHOWN) ? (uint8_t)('0' + number % 10) : '*';
        number /= 10;
    }
}

int lm_valid(const lm_secret_t *s) { return *s < LIMIT; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) { mask_number(*s, obs); }
