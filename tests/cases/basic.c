/* Small functions with an 8-bit secret. Pick one with -DLM_FN=<name>. */
#include <stdint.h>

typedef uint8_t lm_secret_t;
#define LM_OBS_BYTES 1

#ifndef LM_PUB
#define LM_PUB 0
#endif

uint8_t is_42(uint8_t secret)   { return secret == 42; }
uint8_t low_4(uint8_t secret)   { return secret & 0x0F; }
uint8_t identity(uint8_t secret) { return secret; }
uint8_t constant(uint8_t secret) { (void)secret; return 0; }

/* The attacker picks the mask, so the leak depends on the attacker's input. */
uint8_t query(uint8_t secret)   { return secret & (uint8_t)(LM_PUB); }

int lm_valid(const lm_secret_t *s) { (void)s; return 1; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) { obs[0] = LM_FN(*s); }
