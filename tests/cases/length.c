/* Turn a secret number into text, then hide the text. The length still shows.
 * Observable: the output length. */
#include <stdint.h>

typedef uint8_t lm_secret_t;
#define LM_OBS_BYTES 1

static uint8_t to_text(uint8_t value, uint8_t *out) {
    uint8_t len = 0;
    do { out[len++] = (uint8_t)('0' + value % 10); value /= 10; } while (value);
    return len;
}

int lm_valid(const lm_secret_t *s) { (void)s; return 1; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) {
    uint8_t text[3];
    obs[0] = to_text(*s, text);
}
