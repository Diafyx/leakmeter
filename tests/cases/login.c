/* Login check. Secret: does the account exist (bit 8), and its password byte.
 * The attacker sends one fixed password guess. Observable: the error code. */
#include <stdint.h>

typedef uint16_t lm_secret_t;
#define LM_OBS_BYTES 1

#define GUESS 0x5A
enum { OK = 0, NO_SUCH_USER = 1, WRONG_PASSWORD = 2, LOGIN_FAILED = 3 };

uint8_t login(int exists, uint8_t password, uint8_t guess) {
#ifdef GENERIC_ERROR
    if (!exists || password != guess) return LOGIN_FAILED;
#else
    if (!exists) return NO_SUCH_USER;
    if (password != guess) return WRONG_PASSWORD;
#endif
    return OK;
}

int lm_valid(const lm_secret_t *s) { return *s < 512; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) {
    obs[0] = login(*s >> 8, (uint8_t)(*s & 0xFF), GUESS);
}
