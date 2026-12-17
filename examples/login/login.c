/* A login check that tells the caller why it failed. */
#include <stdint.h>

enum { OK, NO_SUCH_USER, WRONG_PASSWORD, LOGIN_FAILED };

static uint8_t login(int account_exists, uint8_t password, uint8_t guess) {
#ifdef GENERIC_ERROR
    if (!account_exists || password != guess) return LOGIN_FAILED;
#else
    if (!account_exists) return NO_SUCH_USER;
    if (password != guess) return WRONG_PASSWORD;
#endif
    return OK;
}
