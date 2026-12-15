"""Tests with the real engines. Run them with `pytest -m engines --no-cov`."""

from pathlib import Path

import pytest

from leakmeter.engines import ENGINES, EngineFailedError, find, run
from leakmeter.harness import build, load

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
    run(["gcc", *flags, programs.test, "-o", program], timeout=60)
    assert run([program], timeout=60).stdout.split() == [f"{i % 4:02x}07" for i in range(100)]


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
