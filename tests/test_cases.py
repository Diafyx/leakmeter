"""Functions with a known answer, and functions that must be refused.

The C files are in tests/cases. The tests that measure them need the real
engines. Run them with `pytest -m engines --no-cov`. The 16-digit card mask
takes several minutes, because Ganak runs out of time before ApproxMC answers.
"""

import math
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

from leakmeter.harness import load
from leakmeter.measure import RefusedError, Trial, measure

CASES = Path(__file__).parent / "cases"
ROOT = Path(__file__).parents[1]
# Enough for every loop in the cases, except the one that must go past it.
UNWIND = 20


@dataclass(frozen=True)
class Case:
    """A function and the answer it must give."""

    name: str
    file: str
    outcomes: int
    defines: tuple[str, ...] = ()
    secrets: int | None = None
    """How many secrets the real code runs with. None if the secret is too large."""

    label: str = "proven"
    """The weakest label that is still right."""

    readme: str = ""
    """The name of the row in the README table, if it has one."""


KNOWN = [
    Case("secret == 42", "basic.c", 2, ("LM_FN=is_42",), 256),
    Case("secret & 0x0F", "basic.c", 16, ("LM_FN=low_4",), 256),
    Case("return secret", "basic.c", 256, ("LM_FN=identity",), 256),
    Case("return 0", "basic.c", 1, ("LM_FN=constant",), 256),
    *[
        Case(
            f"query, attacker sends {pub}",
            "basic.c",
            outcomes,
            ("LM_FN=query", f"LM_PUB={pub}"),
            256,
        )
        for pub, outcomes in (("0x00", 1), ("0x01", 2), ("0x0F", 16), ("0xFF", 256))
    ],
    Case("login, distinct errors", "login.c", 3, (), 512, readme="Login with distinct errors"),
    Case(
        "login, one generic error",
        "login.c",
        2,
        ("GENERIC_ERROR",),
        512,
        readme="Login with one generic error",
    ),
    Case("compare 2 bytes, early exit", "compare.c", 3, ("N=2",), 65536),
    Case("compare 2 bytes, constant time", "compare.c", 2, ("N=2", "CONSTANT_TIME"), 65536),
    Case(
        "compare 16 bytes, early exit",
        "compare.c",
        17,
        readme="16-byte compare that stops at the first wrong byte",
    ),
    Case(
        "compare 16 bytes, constant time",
        "compare.c",
        2,
        ("CONSTANT_TIME",),
        readme="The same compare in constant time",
    ),
    Case("mask 4 digits, show 2", "mask4.c", 100, (), 10000),
    # Ganak runs out of time here, so ApproxMC gives the count.
    Case("mask 16 digits, show 4", "mask16.c", 10000, label="estimated"),
    Case("hidden number, length shows", "length.c", 3, (), 256),
]

# The function in traps.c, and why it must be refused.
TRAPS = {
    "uninitialised": "the same secret can give different outputs",
    "out_of_bounds": r"traps\.c:\d+: .*upper bound",
    "long_loop": f"a loop or recursion can go past the loop bound of {UNWIND}",
    "missing_helper": r"hidden_helper\(\) has no source code",
}


@pytest.mark.engines
@pytest.mark.parametrize("case", KNOWN, ids=lambda case: case.name)
def test_known_answer(case: Case) -> None:
    """The count matches the known answer, and so does running every secret."""
    path = CASES / case.file
    result = measure(load(path), unwind=UNWIND, defines=case.defines, allow_run=True)
    # A fast machine may give an exact count where a slow one needs an estimate.
    # An exact count is always fine. An estimate is fine only where one is expected.
    assert result.label in {"proven", case.label}
    if result.label == "proven":
        assert (result.outcomes, result.low, result.high) == (case.outcomes,) * 3
        assert result.confidence == 1
    else:
        assert result.low <= case.outcomes <= result.high
        assert result.confidence == 0.99
    if case.secrets is None:
        assert result.trial == Trial(skipped="the secret is larger than 16 bits")
    else:
        assert result.trial == Trial(secrets=case.secrets, outcomes=case.outcomes)


@pytest.mark.engines
@pytest.mark.parametrize(("function", "reason"), TRAPS.items(), ids=list(TRAPS))
def test_refused(function: str, reason: str) -> None:
    """A function whose count would be wrong gets no number."""
    path = CASES / "traps.c"
    with pytest.raises(RefusedError, match=reason):
        measure(load(path), unwind=UNWIND, defines=[f"LM_FN={function}"], allow_run=True)


def leak(outcomes: int) -> str:
    """Write the leak the way the README does, such as "1 bit" or "1.58 bits"."""
    bits = math.log2(outcomes)
    number = f"{bits:.0f}" if bits.is_integer() else f"{bits:.2f}"
    return f"{number} bit" if bits == 1 else f"{number} bits"


def test_readme_numbers() -> None:
    """Every row of the table at the top of the README is a case above."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    table = readme.split("| Function |", 1)[1].split("\n\n", 1)[0]
    rows = re.findall(r"^\| (.+?) \| (\d+) \| (.+?) \|$", table, re.MULTILINE)
    expected = [(case.readme, str(case.outcomes), leak(case.outcomes)) for case in KNOWN]
    assert rows == [row for row in expected if row[0]]
