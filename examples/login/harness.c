/* Tells leakmeter what is secret in login.c and what an attacker sees. */
#include "login.c"

/* The secret: does the account exist, and what is its password? */
typedef struct {
    uint8_t exists;
    uint8_t password;
} lm_secret_t;

/* Which secrets are possible? Here a yes or no, and any password. */
int lm_valid(const lm_secret_t *s) { return s->exists <= 1; }

/* The attacker tries the password 0x5A and sees one byte, the error code. */
#define LM_OBS_BYTES 1
void lm_observe(const lm_secret_t *s, uint8_t *obs) {
    obs[0] = login(s->exists, s->password, 0x5A);
}
