/* Functions that leakmeter must refuse to measure. Pick one with -DLM_FN=<name>. */
#include <stdint.h>

typedef uint8_t lm_secret_t;
#define LM_OBS_BYTES 1

/* Reads memory that was never set, so the output is not decided by the secret. */
uint8_t uninitialised(uint8_t secret) { uint8_t x[2]; x[0] = secret; return x[1]; }

/* Reads past the end of the table when secret > 3. */
uint8_t out_of_bounds(uint8_t secret) {
    static const uint8_t table[4] = {1, 2, 3, 4};
    return table[secret];
}

/* Needs up to 255 loop steps. With a lower bound, paths would be lost. */
uint8_t long_loop(uint8_t secret) {
    uint8_t n = 0;
    while (secret) { secret--; n++; }
    return n;
}

/* The helper lives in another file that CBMC cannot see. It could copy the secret out. */
void hidden_helper(uint8_t secret, uint8_t *out);
uint8_t missing_helper(uint8_t secret) { uint8_t out = 0; hidden_helper(secret, &out); return out; }

int lm_valid(const lm_secret_t *s) { (void)s; return 1; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) { obs[0] = LM_FN(*s); }
