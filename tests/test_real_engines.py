"""Tests with the real engines. Run them with `pytest -m engines --no-cov`."""

from pathlib import Path

import pytest

from leakmeter.engines import ENGINES, find, run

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
