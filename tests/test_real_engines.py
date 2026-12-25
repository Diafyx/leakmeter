"""Tests with the real engines. Run them with `pytest -m engines --no-cov`."""

from pathlib import Path

import pytest

from leakmeter.cli import main
from leakmeter.engines import ENGINES, EngineFailedError, EngineTimeoutError, find, run
from leakmeter.harness import build, load
from leakmeter.measure import RefusedError, Result, Trial, measure

pytestmark = pytest.mark.engines


@pytest.mark.parametrize("name", ENGINES)
def test_real_engine_is_found(name: str) -> None:
    """The real version output contains the marker we look for."""
    assert find(name).is_file()


def test_real_counts(tmp_path: Path) -> None:
    """Both counters answer 3 for "a or b" on the two variables we ask about."""
    formula = tmp_path / "or.cnf"
    formula.write_text("c t pmc\np cnf 3 1\n1 2 0\nc p show 1 2 0\n")
    exact = run([find("ganak"), "--mode", "0", "--prob", "0", formula], timeout=60, ok=(0, 10, 20))
    assert "\nc s exact arb int 3\n" in exact.stdout
    estimate = run([find("approxmc"), formula], timeout=60, ok=(0, 10, 20))
    assert "\ns mc 3\n" in estimate.stdout


def test_real_cbmc_proves_and_refutes(tmp_path: Path) -> None:
    """Exit code 0 means proven, and 10 means CBMC found a counterexample."""
    program = tmp_path / "check.c"
    program.write_text('int main(void) { int x; __CPROVER_assert(x == x || 0, "same"); }\n')
    assert run([find("cbmc"), program], timeout=60, ok=(0, 10)).returncode == 0
    program.write_text('int main(void) { int x; __CPROVER_assert(x != 7, "never 7"); }\n')
    assert run([find("cbmc"), program], timeout=60, ok=(0, 10)).returncode == 10


@pytest.mark.parametrize(
    "folder",
    ["plain", "a b", "it's", 'a "b"', "a\\new", "end\\", "a$HOME;b", "ü#%", "a\nb", "a??/b"],
)
def test_real_programs(tmp_path: Path, folder: str) -> None:
    """CBMC and gcc accept the programs, whatever the user's folder is called."""
    harness = tmp_path / folder / ".leakmeter" / "low.c"
    harness.parent.mkdir(parents=True)
    source = harness.parent.parent / "low.h"
    source.write_text("static unsigned char low(unsigned char x) { return x & LM_PUB; }\n")
    harness.write_text(
        '#include "../low.h"\n'
        "typedef unsigned char lm_secret_t;\n"
        "#define LM_OBS_BYTES 2\n"
        "int lm_valid(const lm_secret_t *s) { return *s < 100; }\n"
        "void lm_observe(const lm_secret_t *s, unsigned char *o) { o[0] = low(*s); o[1] = 7; }\n"
    )
    out = tmp_path / "out"
    out.mkdir()
    programs = build(load(harness), out)

    cbmc: list[str | Path] = [find("cbmc"), "-DLM_PUB=3", "--unwind", "2"]
    run([*cbmc, "--unwinding-assertions", programs.safety], timeout=60)
    run([*cbmc, "--no-standard-checks", programs.same_output], timeout=60)
    formula = out / "count.cnf"
    write: list[str | Path] = ["--no-standard-checks", "--dimacs", "--outfile", formula]
    run([*cbmc, *write, programs.count], timeout=60, ok=(0, 10))
    for i in range(2):
        assert f"c main::1::lm_o{i}!0@1#" in formula.read_text()

    program = out / "test"
    flags = ["-std=c11", "-Wall", "-Wextra", "-Werror", "-DLM_PUB=3"]
    run(["gcc", *flags, programs.test, programs.driver, "-o", program], timeout=60)
    assert run([program, out], timeout=60).stdout.split() == [f"{i % 4:02x}07" for i in range(100)]


def test_real_compiler_sees_another_size(tmp_path: Path) -> None:
    """If an included file changes LM_OBS_BYTES, the programs don't compile."""
    (tmp_path / "other.h").write_text("#undef LM_OBS_BYTES\n#define LM_OBS_BYTES 3\n")
    harness = tmp_path / "harness.c"
    harness.write_text(
        "typedef unsigned char lm_secret_t;\n"
        "#define LM_OBS_BYTES 1\n"
        '#include "other.h"\n'
        "int lm_valid(const lm_secret_t *s) { return *s < 9; }\n"
        "void lm_observe(const lm_secret_t *s, unsigned char *o) { o[0] = o[1] = o[2] = *s; }\n"
    )
    out = tmp_path / "out"
    out.mkdir()
    programs = build(load(harness), out)
    with pytest.raises(EngineFailedError, match="LM_OBS_BYTES is not 1 here"):
        run([find("cbmc"), programs.safety], timeout=60)


# REAL(a, b) is a for CBMC and b in the real program. A bug in CBMC's view of the
# code would look like this.
REAL = """
#ifdef __CPROVER__
#define REAL(a, b) (a)
#else
#define REAL(a, b) (b)
#endif
"""


def real_measure(
    tmp_path: Path, body: str, *, valid: str = "1", before: str = "", timeout: float = 60
) -> Result:
    """Measure a function with a one-byte secret s and a one-byte output."""
    path = tmp_path / "harness.c"
    path.write_text(
        "#include <stdio.h>\n#include <stdlib.h>\n#include <pthread.h>\n"
        "typedef unsigned char lm_secret_t;\n"
        "#define LM_OBS_BYTES 1\n"
        f"int lm_valid(const lm_secret_t *p) {{ unsigned s = *p; (void)s; return {valid}; }}\n"
        f"{before}\n"
        "void lm_observe(const lm_secret_t *p, unsigned char *o) {\n"
        f"unsigned s = *p; {body} }}\n"
    )
    return measure(load(path), unwind=10, timeout=timeout, allow_run=True)


@pytest.mark.parametrize(
    ("body", "before", "outcomes"),
    [
        ("o[0] = s == 42;", "", 2),
        ("o[0] = 5;", "", 1),
        ("o[0] = t[s & 7];", "static const unsigned char t[8] = {1, 5, 5, 7, 9, 1, 2, 3};", 6),
        ("static int n; n++; o[0] = (s & 1) + n;", "", 2),
        ('fprintf(stderr, "%u", s); puts("x"); o[0] = s & 3;', "", 4),
        ("if (s > 255) abort(); o[0] = s & 3;", "", 4),
        ('__asm__("" : "+r"(s)); o[0] = s & 3;', "", 4),
        ("o[0] = s & 3;", 'int unused(int x) { __asm__("nop"); return x; }', 4),
    ],
)
def test_real_measure(tmp_path: Path, body: str, before: str, outcomes: int) -> None:
    """Known answers come out exact and proven."""
    result = real_measure(tmp_path, body, before=before)
    assert (result.outcomes, result.label) == (outcomes, "proven")
    assert result.trial == Trial(secrets=256, outcomes=outcomes)


@pytest.mark.parametrize(
    ("body", "before", "reason"),
    [
        # CBMC alone calls each of these safe, and the count would be wrong.
        ("if (s == 42) exit(1); o[0] = 0;", "", r"it can call exit\(\)"),
        ("if (s == 42) _Exit(1); o[0] = 0;", "", r"it can call _Exit\(\)"),
        ("if (s == 42) abort(); o[0] = 0;", "", r"it can call abort\(\)"),
        ("if (s == 42) pthread_exit(0); o[0] = 0;", "", r"it can call pthread_exit\(\)"),
        ("if (s == 42) while (1); o[0] = 0;", "", "past the loop bound of 10"),
        ("if (s == 42) for (;;) {} o[0] = 0;", "", "past the loop bound of 10"),
        ("__CPROVER_assume(s != 42); o[0] = 0;", "", "must not skip secrets"),
        ('__asm__("xorl %0, %0" : "+r"(s)); o[0] = s;', "", r"lm_observe\(\) uses assembly"),
        ("o[0] = (s & 1) + c;", "extern unsigned char c;", "can give different outputs"),
        ("if (!c) c = rand() | 1; o[0] = s + c;", "static int c;", "can give different outputs"),
        # CBMC reports these by itself.
        ("", "", "can give different outputs"),
        ("int t[4] = {0}; o[0] = t[s];", "", r"harness.c:\d+: .*bound"),
        ("int i = 0; while (i < (int)s) i++; o[0] = i;", "", "past the loop bound of 10"),
        ("o[0] = hidden(s);", "int hidden(int);", r"hidden\(\) has no source code"),
    ],
)
def test_real_refusal(tmp_path: Path, body: str, before: str, reason: str) -> None:
    """Functions whose count could be wrong are refused."""
    with pytest.raises(RefusedError, match=reason):
        real_measure(tmp_path, body, before=before)


@pytest.mark.parametrize("valid", ["0", "s > 255"])
def test_real_no_valid_secret(tmp_path: Path, valid: str) -> None:
    """A harness that accepts no secret is refused."""
    with pytest.raises(RefusedError, match="lm_valid accepts no secret"):
        real_measure(tmp_path, "o[0] = s;", valid=valid)


@pytest.mark.parametrize(
    ("body", "reason"),
    [
        ("o[0] = REAL(s & 1, s & 3);", "count 2 outcomes, .* all 256 secrets gives 4"),
        ("if (s == 42) REAL(0, (abort(), 0)); o[0] = 0;", r"with the secret 2a \(hex\)"),
        ("if (s == 42) REAL(0, (exit(0), 0)); o[0] = 0;", r"with the secret 2a \(hex\)"),
        ("if (s == 42) REAL(o, (unsigned char *)8)[0] = 0; o[0] = 0;", r"secret 2a \(hex\)"),
    ],
)
def test_real_trial_refuses(tmp_path: Path, body: str, reason: str) -> None:
    """Running the code finds what CBMC does not see."""
    with pytest.raises(RefusedError, match=reason):
        real_measure(tmp_path, body, before=REAL)


@pytest.mark.parametrize("body", ["for (;;) {}", 'for (;;) puts("too much text");'])
def test_real_trial_never_ends(tmp_path: Path, body: str) -> None:
    """A program that never ends is stopped, also if it prints all the time."""
    result = real_measure(
        tmp_path, f"REAL(0, ({{ {body} 0; }})); o[0] = 0;", before=REAL, timeout=5
    )
    assert result.trial == Trial(skipped="it took longer than 5 s")


def test_real_trial_limits(tmp_path: Path) -> None:
    """The code gets 1 GiB of memory, no way to fill the disk, and no environment."""
    checks = """
    static int limited(void) {
      int blocks = 0;
      while (blocks < 2000 && malloc(1 << 20)) blocks++;
      FILE *file = fopen("lm_big", "w");
      int full = !file || fputs("text", file) < 0 || fclose(file);
      return blocks < 1024 && full && !getenv("PATH");
    }
    """
    before = f"{REAL}\n#ifndef __CPROVER__\n{checks}\n#endif"
    result = real_measure(tmp_path, "o[0] = REAL(1, limited() ? 1 : s);", before=before)
    assert result.trial == Trial(secrets=256, outcomes=1)
    assert not Path("lm_big").exists()


@pytest.mark.parametrize(
    ("secret", "trial"),
    [
        ("unsigned short", Trial(secrets=65536, outcomes=200)),
        ("struct { unsigned char low, high; }", Trial(secrets=65536, outcomes=200)),
        ("unsigned int", Trial(skipped="the secret is larger than 16 bits")),
    ],
)
def test_real_secret_sizes(tmp_path: Path, secret: str, trial: Trial) -> None:
    """Every secret of two bytes is tried, and larger ones are not."""
    path = tmp_path / "harness.c"
    path.write_text(
        f"typedef {secret} lm_secret_t;\n"
        "#define LM_OBS_BYTES 1\n"
        "int lm_valid(const lm_secret_t *s) { return 1; }\n"
        "void lm_observe(const lm_secret_t *s, unsigned char *o) {\n"
        "  const unsigned char *b = (const unsigned char *)s;\n"
        "  o[0] = (b[0] ^ b[1]) % 200;\n}\n"
    )
    result = measure(load(path), unwind=2, timeout=120, allow_run=True)
    assert (result.outcomes, result.label, result.trial) == (200, "proven", trial)


def test_real_bool_in_the_secret(tmp_path: Path) -> None:
    """CBMC alone counts 256 outcomes here. The right answer is 6."""
    path = tmp_path / "harness.c"
    path.write_text(
        "struct user { _Bool admin[1]; unsigned char pin; };\n"
        "typedef struct { struct user user; } lm_secret_t;\n"
        "#define LM_OBS_BYTES 1\n"
        "int lm_valid(const lm_secret_t *s) { return s->user.pin < 3; }\n"
        "void lm_observe(const lm_secret_t *s, unsigned char *o) {\n"
        "  o[0] = s->user.admin[0] * 10 + s->user.pin;\n}\n"
    )
    with pytest.raises(RefusedError, match="has a _Bool in it"):
        measure(load(path), unwind=2)


def test_real_code_that_does_not_compile(tmp_path: Path) -> None:
    """The error shows what the compiler said."""
    with pytest.raises(EngineFailedError, match="nothing_here"):
        real_measure(tmp_path, "o[0] = nothing_here;")


def test_real_estimate(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """If Ganak runs out of time, ApproxMC's range holds the true count."""

    def slow(*_: object) -> int:
        message = "ganak ran too long"
        raise EngineTimeoutError(message)

    monkeypatch.setattr("leakmeter.measure._exact", slow)
    result = real_measure(tmp_path, "o[0] = s % 200;")
    assert result.label == "estimated"
    assert result.low <= 200 <= result.high
    assert result.high <= 256


def test_real_command(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """The README shows exactly what the command prints for the login example."""
    root = Path(__file__).parents[1]
    monkeypatch.chdir(root)
    harness = "examples/login/harness.c"
    assert main(["measure", harness]) == 0
    assert f"```\n{capsys.readouterr().out}```\n" in (root / "README.md").read_text("utf-8")

    assert main(["measure", harness, "-D", "GENERIC_ERROR", "--allow-run"]) == 0
    out = capsys.readouterr().out
    assert "1.00 bits per call (2 outcomes), proven" in out
    assert "yes, 512 secrets gave 2 outcomes" in out
