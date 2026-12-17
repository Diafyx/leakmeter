"""Turn a harness into the C programs that a measurement needs.

A harness is a small C file that says what the secret is and what an attacker
sees. This module reads it and writes new programs that include it. It never
runs anything, and it never changes the user's files.
"""

import re
from dataclasses import dataclass
from pathlib import Path

MAX_OBS_BYTES = 1024
# How much memory the user's code gets when it runs.
MAX_MEMORY = 2**30

# What a harness must define, how to recognise it, and an example for the error.
_CONTRACT = (
    ("lm_secret_t", r"\blm_secret_t\s*;", "typedef uint8_t lm_secret_t;"),
    ("LM_OBS_BYTES", r"^[ \t]*#[ \t]*define[ \t]+LM_OBS_BYTES\b", "#define LM_OBS_BYTES 1"),
    (
        "lm_valid",
        r"\blm_valid\s*\([^;{}]*\)\s*\{",
        "int lm_valid(const lm_secret_t *s) { return 1; }",
    ),
    (
        "lm_observe",
        r"\blm_observe\s*\([^;{}]*\)\s*\{",
        "void lm_observe(const lm_secret_t *s, uint8_t *obs) { obs[0] = check(*s); }",
    ),
)

_TEXT_OR_COMMENT = re.compile(
    r""" "(?:\\.|[^"\\\n])*" | '(?:\\.|[^'\\\n])*' | //[^\n]* | /\*.*?\*/ """,
    re.DOTALL | re.VERBOSE,
)

# C has no way to write these in an #include line, and CBMC 6.11.0 crashes on a
# path with a double quote. "??" can start a trigraph, such as "??/" for "\".
_NOT_IN_INCLUDE = re.compile(r'["\n\r]|\?\?')


class HarnessError(Exception):
    """A harness can't be used. The message says what to change."""


@dataclass(frozen=True)
class Harness:
    """A harness that has every part of the contract."""

    path: Path
    obs_bytes: int
    """How many bytes the attacker sees."""


@dataclass(frozen=True)
class Programs:
    """The programs written for one harness."""

    safety: Path
    """For CBMC, with its standard checks on: is the code safe to analyse?"""

    same_output: Path
    """For CBMC: does the same secret always give the same output?"""

    count: Path
    """For CBMC: writes the formula. Variable lm_o<i> holds byte i of the output."""

    test: Path
    """The user's code, to compile together with the driver."""

    driver: Path
    """Prints the output of every valid secret, one per line.

    Each secret runs in a new process, so nothing is left over from the one
    before. The program ends with exit code 3 if the secret is larger than 2
    bytes, 4 if the code stops on a secret, and 5 if it can't start a process.
    """


def load(path: Path) -> Harness:
    """Read a harness and check that no part of the contract is missing.

    This looks only at the text of the harness itself, not at files it includes.
    It finds common mistakes early. The C compiler still has the last word.
    """
    if _NOT_IN_INCLUDE.search(path.name):
        message = f"{path.name!r} can't be included from C. Rename it without \", ?? or line breaks"
        raise HarnessError(message)
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as error:
        message = f"{path} can't be read: {error.strerror}"
        raise HarnessError(message) from error

    code = _strip(text)
    missing = [
        f"  {name}, for example: {example}"
        for name, pattern, example in _CONTRACT
        if not re.search(pattern, code, re.MULTILINE)
    ]
    if missing:
        message = "\n".join([f"{path} does not define:", *missing])
        if re.search(r"\blm_secret_t\s*\[", code):
            message += "\nlm_secret_t can't be an array. Put the array in a struct."
        raise HarnessError(message)
    return Harness(path.absolute(), _obs_bytes(path, code))


def build(harness: Harness, folder: Path) -> Programs:
    """Write the programs into a folder. A file that already exists is an error."""
    if _NOT_IN_INCLUDE.search(str(folder)):
        message = f"{str(folder)!r} can't hold C programs. Use a path without \", ?? or line breaks"
        raise HarnessError(message)
    start = _start(_include(harness.path, folder), harness.obs_bytes)
    programs = Programs(
        safety=folder / "lm_safety.c",
        same_output=folder / "lm_same_output.c",
        count=folder / "lm_count.c",
        test=folder / "lm_test.c",
        driver=folder / "lm_driver.c",
    )
    _write(programs.safety, _CHECK_ASSUMPTIONS + start + _MUST_RETURN + _for_cbmc(_SAFETY))
    _write(programs.same_output, start + _for_cbmc(_same_output(harness.obs_bytes)))
    _write(programs.count, start + _for_cbmc(_count(harness.obs_bytes)))
    _write(programs.test, start + _TEST)
    _write(programs.driver, _DRIVER)
    return programs


def _strip(text: str) -> str:
    """Remove comments and the contents of strings, as they are not code."""
    joined = text.replace("\\\n", "")
    return _TEXT_OR_COMMENT.sub(lambda m: " " if m[0].startswith("/") else '""', joined)


def _obs_bytes(path: Path, code: str) -> int:
    """Return the value of LM_OBS_BYTES, which must be a plain number."""
    found = re.findall(r"^[ \t]*#[ \t]*define[ \t]+LM_OBS_BYTES\b(.*)$", code, re.MULTILINE)
    values = {value.strip() for value in found}
    if len(values) > 1:
        message = f"{path} gives LM_OBS_BYTES more than one value: {', '.join(sorted(values))}"
        raise HarnessError(message)
    value = values.pop()
    if not re.fullmatch(r"[1-9][0-9]{0,3}", value) or int(value) > MAX_OBS_BYTES:
        message = (
            f"{path}: LM_OBS_BYTES must be a plain number from 1 to {MAX_OBS_BYTES}, not {value!r}"
        )
        raise HarnessError(message)
    return int(value)


def _include(path: Path, folder: Path) -> str:
    """Return a path for the #include line.

    If the harness is in a folder that C can't name, this goes through a link
    with a safe name. Files that the harness includes are still found.
    """
    if not _NOT_IN_INCLUDE.search(path.as_posix()):
        return path.as_posix()
    link = folder / "lm_harness"
    link.symlink_to(path.parent, target_is_directory=True)
    return f"{link.name}/{path.name}"


def _write(path: Path, text: str) -> None:
    """Create a file. It never replaces one."""
    # surrogateescape keeps a path that is not valid UTF-8 as it is.
    with path.open("x", encoding="utf-8", errors="surrogateescape", newline="\n") as file:
        file.write(text)


def _start(include: str, obs_bytes: int) -> str:
    """Include the harness, and stop if the compiler sees a different LM_OBS_BYTES."""
    return f"""\
#include "{include}"
#if LM_OBS_BYTES != {obs_bytes}
#error "LM_OBS_BYTES is not {obs_bytes} here. Define it once, as a plain number."
#endif
"""


# CBMC silently leaves out every secret that breaks an assumption or ends the
# program, so the count would be too low. These make it report them instead.
_CHECK_ASSUMPTIONS = """\
#define __CPROVER_assume(...) \\
  __CPROVER_assert((__VA_ARGS__), "the code must not skip secrets with __CPROVER_assume")
"""
_MUST_RETURN = "#undef __CPROVER_assume\n" + "".join(
    f"void {name}({argument}) {{\n"
    f'  __CPROVER_assert(0, "the function must return, but it can call {name}()");\n'
    "  __CPROVER_assume(0);\n"
    "}\n"
    for name, argument in (
        ("exit", "int lm_status"),
        ("_Exit", "int lm_status"),
        ("abort", "void"),
        ("pthread_exit", "void *lm_value"),
        ("thrd_exit", "int lm_status"),
    )
)


def _for_cbmc(body: str) -> str:
    """Return a main function that runs the body for any possible secret."""
    return f"""\
lm_secret_t nondet_lm_secret(void);
unsigned char nondet_lm_byte(void);
void __CPROVER_initialize(void);
int main(void) {{
  lm_secret_t lm_s = nondet_lm_secret();
  __CPROVER_assume(lm_valid(&lm_s));
{body}  return 0;
}}
"""


_SAFETY = """\
  unsigned char lm_out[LM_OBS_BYTES];
  lm_observe(&lm_s, lm_out);
"""


def _same_output(obs_bytes: int) -> str:
    """Run the function twice on one secret. Both outputs must match.

    Before the second run, CBMC sets every global and static variable again.
    Without that, the second run could reuse a value that the first one kept,
    such as a random number, and the outputs would match by accident.
    """
    # One line per byte, not a loop: a loop would count against the loop bound.
    checks = "".join(
        f'  __CPROVER_assert(lm_a[{i}] == lm_b[{i}], "same secret, same output");\n'
        for i in range(obs_bytes)
    )
    return f"""\
  unsigned char lm_a[LM_OBS_BYTES], lm_b[LM_OBS_BYTES];
  lm_observe(&lm_s, lm_a);
  __CPROVER_initialize();
  lm_observe(&lm_s, lm_b);
{checks}"""


def _count(obs_bytes: int) -> str:
    """Copy each output byte to a variable that is easy to find in the formula."""
    copies = "".join(
        f"  unsigned char lm_o{i} = nondet_lm_byte();\n"
        f"  __CPROVER_assume(lm_o{i} == lm_out[{i}]);\n"
        for i in range(obs_bytes)
    )
    return f'{_SAFETY}{copies}  __CPROVER_assert(0, "end reached");\n'


# The user's code and the driver are separate files, so their names can't clash.
_TEST = """\
unsigned long lm_secret_bytes(void) { return sizeof(lm_secret_t); }
unsigned long lm_obs_bytes(void) { return LM_OBS_BYTES; }
int lm_run(const unsigned char *lm_raw, unsigned char *lm_out) {
  lm_secret_t lm_s;
  unsigned char *lm_to = (unsigned char *)&lm_s;
  for (unsigned long lm_i = 0; lm_i < sizeof lm_s; lm_i++) lm_to[lm_i] = lm_raw[lm_i];
  if (!lm_valid(&lm_s)) return 0;
  lm_observe(&lm_s, lm_out);
  return 1;
}
"""

_DRIVER = r"""#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
unsigned long lm_secret_bytes(void);
unsigned long lm_obs_bytes(void);
int lm_run(const unsigned char *raw, unsigned char *out);
extern char **environ;

static int limit(int what, rlim_t most) {
  struct rlimit value = {most, most};
  return setrlimit(what, &value);
}

/* Runs the user's code on one secret. What it prints is thrown away. */
static void child(int result, const unsigned char *raw) {
  static char *nothing[1];
  static unsigned char out[1 + MAX_OBS_BYTES];
  int null = open("/dev/null", O_RDWR);
  if (null < 0 || dup2(null, 0) < 0 || dup2(null, 1) < 0 || dup2(null, 2) < 0) _exit(1);
  environ = nothing;
  signal(SIGXFSZ, SIG_IGN);
  out[0] = (unsigned char)lm_run(raw, out + 1);
  size_t size = 1 + lm_obs_bytes();
  _exit(write(result, out, size) == (ssize_t)size ? 0 : 1);
}

int main(int count, char **arguments) {
  static unsigned char out[1 + MAX_OBS_BYTES];
  size_t size = 1 + lm_obs_bytes();
  if (lm_secret_bytes() > 2) return 3;
  /* Files with a relative name belong in the temporary folder. */
  if (count != 2 || chdir(arguments[1])) return 5;
  if (limit(RLIMIT_AS, MAX_MEMORY) || limit(RLIMIT_FSIZE, 0) || limit(RLIMIT_CORE, 0)) return 5;
  for (unsigned v = 0; v < (lm_secret_bytes() == 1 ? 256u : 65536u); v++) {
    unsigned char raw[2] = {(unsigned char)v, (unsigned char)(v >> 8)};
    int ends[2], status;
    if (pipe(ends)) return 5;
    pid_t id = fork();
    if (id < 0) return 5;
    if (id == 0) {
      close(ends[0]);
      child(ends[1], raw);
    }
    close(ends[1]);
    size_t have = 0;
    ssize_t n;
    while (have < size && (n = read(ends[0], out + have, size - have)) > 0) have += (size_t)n;
    close(ends[0]);
    if (waitpid(id, &status, 0) != id) return 5;
    if (status != 0 || have != size) {
      printf("stopped %02x", raw[0]);
      if (lm_secret_bytes() == 2) printf(" %02x", raw[1]);
      putchar('\n');
      return fflush(stdout) ? 5 : 4;
    }
    if (!out[0]) continue;
    for (size_t i = 1; i < size; i++) printf("%02x", out[i]);
    putchar('\n');
  }
  return fflush(stdout) ? 5 : 0;
}
""".replace("MAX_OBS_BYTES", str(MAX_OBS_BYTES)).replace("MAX_MEMORY", f"{MAX_MEMORY}UL")
