"""Tests for measuring, with fake engines."""

import json
import math
import subprocess
from collections.abc import Collection
from pathlib import Path

import pytest

from leakmeter import measure as module
from leakmeter.engines import EngineError, EngineNotFoundError, EngineTimeoutError
from leakmeter.harness import Harness, load
from leakmeter.measure import DELTA, EngineAnswerError, RefusedError, Result, measure

# Two output bytes: the first has 3 bits that can change, the second is always 7.
MAPS = (
    "c main::1::lm_o0!0@1#1 9 9 9 9 9 9 9 9\n"
    "c main::1::lm_o0!0@1#2 1 -2 3 FALSE FALSE FALSE FALSE FALSE\n"
    "c main::1::lm_o1!0@1#2 TRUE TRUE TRUE FALSE FALSE FALSE FALSE FALSE\n"
)
FORMULA = "p cnf 9 2\n1 2 0\n-3 4 0\n" + MAPS
SYMBOLS = 'Symbol......: main\nValue.......: {\n  asm("" : "+r"(x));\n}\n\nSymbol......: other\n'
FAILED = {"description": "end reached", "status": "FAILURE"}


class Fakes:
    """Answers for each engine run. A test changes the one it is about."""

    def __init__(self) -> None:
        """Start with a function that has 5 outcomes and passes every check."""
        self.symbols = SYMBOLS
        self.used = "\nmain /* main */\n\nused /* used */\n"
        self.safety: object = []
        self.count: object = [FAILED]
        self.same_output: object = []
        self.formula = FORMULA
        self.ganak: str | None = "c o hello\nc s exact arb int 5\n"
        self.approxmc: str | None = "s mc 5\n"
        self.commands: list[list[str]] = []
        self.timeouts: dict[str, float] = {}
        self.counted = ""

    def run(
        self, command: list[str | Path], *, timeout: float, ok: Collection[int]
    ) -> subprocess.CompletedProcess[str]:
        """Stand in for engines.run."""
        arguments = [str(part) for part in command]
        self.commands.append(arguments)
        name, last = arguments[0], Path(arguments[-1])
        self.timeouts[name] = timeout
        code = 0
        if name != "cbmc":
            self.counted = last.read_text(encoding="utf-8")
            answer = self.ganak if name == "ganak" else self.approxmc
            assert 20 in ok
        elif "--show-symbol-table" in arguments:
            answer = self.symbols
        elif "--list-goto-functions" in arguments:
            answer = self.used
        elif "--outfile" in arguments:
            Path(arguments[arguments.index("--outfile") + 1]).write_text(self.formula)
            answer = ""
        else:
            checks = getattr(self, last.stem.removeprefix("lm_"))
            code = 10 if checks else 0
            answer = None if checks is None else json.dumps([{"program": "x"}, {"result": checks}])
            if isinstance(checks, str):
                answer = checks
        if answer is None:
            message = f"{name} ran too long"
            raise EngineTimeoutError(message)
        return subprocess.CompletedProcess(arguments, code, answer, "")


@pytest.fixture
def fakes(monkeypatch: pytest.MonkeyPatch) -> Fakes:
    """Replace every engine."""
    fakes = Fakes()
    monkeypatch.setattr(module, "run", fakes.run)
    monkeypatch.setattr(module, "find", Path)
    monkeypatch.setattr("shutil.which", lambda name: name)
    return fakes


@pytest.fixture
def target(tmp_path: Path) -> Harness:
    """Return a harness with two output bytes."""
    path = tmp_path / "harness.c"
    path.write_text(
        "typedef unsigned char lm_secret_t;\n"
        "#define LM_OBS_BYTES 2\n"
        "int lm_valid(const lm_secret_t *s) { return 1; }\n"
        "void lm_observe(const lm_secret_t *s, unsigned char *o) { o[0] = *s; o[1] = 7; }\n"
    )
    return load(path)


def test_proven(fakes: Fakes, target: Harness) -> None:
    """An exact count with every check passed is proven."""
    result = measure(target, unwind=9, defines=["SIZE=4"], timeout=7)
    assert result == Result(5, 5, 5, 1.0, exact=True, same_output=True)
    assert result.label == "proven"
    assert result.bits == math.log2(5)
    assert fakes.timeouts == {"cbmc": 7, "ganak": 7}
    # The counter sees the clauses and is asked about the output bits only.
    assert fakes.counted == "c t pmc\np cnf 9 2\n1 2 0\n-3 4 0\nc p show 1 2 3 0\n"


def test_options(fakes: Fakes, target: Harness) -> None:
    """The proofs keep CBMC's checks on, and the count has no chance of error."""
    measure(target, unwind=9, defines=["SIZE=4"])
    cbmc = [command for command in fakes.commands if command[0] == "cbmc"]
    assert all(command[1:4] == ["-DSIZE=4", "--unwind", "9"] for command in cbmc)
    safety = next(c for c in cbmc if c[-1].endswith("lm_safety.c") and "--json-ui" in c)
    assert {"--unwinding-assertions", "--no-self-loops-to-assumptions"} < set(safety)
    assert "--no-standard-checks" not in safety
    assert fakes.commands[-1][:-1] == ["ganak", "--mode", "0", "--prob", "0"]


def test_estimated(fakes: Fakes, target: Harness) -> None:
    """Without an exact count, the result has a range and a confidence."""
    fakes.ganak = None
    result = measure(target, unwind=9, timeout=7)
    # 5 / 1.8 = 2.8 and 5 * 1.8 = 9, but three bits can't have more than 8 values.
    assert result == Result(5, 3, 8, 1 - DELTA, exact=False, same_output=True)
    assert result.label == "estimated"
    assert fakes.commands[-1][1:-1] == ["--epsilon", "0.8", "--delta", "0.01"]
    assert fakes.timeouts["approxmc"] == 300


def test_estimate_above_the_highest_count(fakes: Fakes, target: Harness) -> None:
    """An estimate is never higher than the output bits allow."""
    fakes.ganak, fakes.approxmc = None, "s mc 14\n"
    result = measure(target, unwind=9)
    assert (result.outcomes, result.low, result.high) == (8, 8, 8)


@pytest.mark.parametrize(("ganak", "high"), [("c s exact arb int 5\n", 5), (None, 8)])
def test_same_output_not_decided(
    fakes: Fakes, target: Harness, ganak: str | None, high: int
) -> None:
    """If that proof runs out of time, the secret alone may cause fewer outcomes."""
    fakes.same_output, fakes.ganak = None, ganak
    result = measure(target, unwind=9)
    assert (result.label, result.low, result.high) == ("estimated", 1, high)
    assert not result.same_output


@pytest.mark.parametrize("name", ["safety", "count", "approxmc"])
def test_out_of_time(fakes: Fakes, target: Harness, name: str) -> None:
    """Without the other proofs or any count, there is no result."""
    fakes.ganak = None
    setattr(fakes, name, None)
    with pytest.raises(EngineTimeoutError):
        measure(target, unwind=9)


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("unwinding assertion loop 0", "code.c:4: a loop or recursion can go past the loop bound"),
        ("recursion unwinding assertion", "past the loop bound of 9"),
        ("no body for callee helper", r"code.c:4: helper\(\) has no source code here"),
        ("array bounds", "code.c:4: array bounds"),
    ],
)
def test_refused(fakes: Fakes, target: Harness, text: str, reason: str) -> None:
    """A failed check gives a reason that names the place."""
    place = {"file": "/src/code.c", "line": "4"}
    passed = {"description": "fine", "status": "SUCCESS"}
    failed = {"description": text, "status": "FAILURE", "sourceLocation": place}
    fakes.safety = [passed, failed, failed]
    with pytest.raises(RefusedError, match=reason) as error:
        measure(target, unwind=9)
    assert "\n" not in str(error.value)
    assert "fine" not in str(error.value)


def test_refused_in_our_own_program(
    monkeypatch: pytest.MonkeyPatch, fakes: Fakes, target: Harness
) -> None:
    """The place is left out if it is in a temporary file the user never sees."""

    def run(command: list[str | Path], **limits: object) -> subprocess.CompletedProcess[str]:
        place = {"file": str(command[-1]), "line": "4"}
        fakes.safety = [{"description": "x()", "status": "FAILURE", "sourceLocation": place}]
        return Fakes.run(fakes, command, **limits)  # type: ignore[arg-type]

    monkeypatch.setattr(module, "run", run)
    with pytest.raises(RefusedError, match=r"^x\(\)$"):
        measure(target, unwind=9)


def test_output_not_from_the_secret(fakes: Fakes, target: Harness) -> None:
    """A different output for the same secret is refused."""
    fakes.same_output = [{"description": "same secret, same output", "status": "FAILURE"}]
    with pytest.raises(RefusedError, match="the same secret can give different outputs"):
        measure(target, unwind=9)


def test_no_valid_secret(fakes: Fakes, target: Harness) -> None:
    """Every proof passes if there is no secret, so this needs its own check."""
    fakes.count = []
    with pytest.raises(RefusedError, match="lm_valid accepts no secret"):
        measure(target, unwind=9)


def test_assembly(fakes: Fakes, target: Harness) -> None:
    """Assembly is refused, but only in functions that can run."""
    block = 'Symbol......: {}\nValue.......: {{\n  asm("nop" : : );\n}}\n\n'
    fakes.symbols = SYMBOLS + block.format("not_used")
    assert measure(target, unwind=9).label == "proven"
    fakes.symbols += block.format("used")
    with pytest.raises(RefusedError, match=r"^used\(\) uses assembly code, which CBMC skips$"):
        measure(target, unwind=9)
    fakes.used = ""
    with pytest.raises(EngineAnswerError, match="did not list"):
        measure(target, unwind=9)


@pytest.mark.parametrize(
    "answer",
    ["", "[1]", '[{"result": [{}]}]', '[{"result": [{"status": "SUCCESS", "description": ""}]}]'],
)
def test_unreadable_proof(fakes: Fakes, target: Harness, answer: str) -> None:
    """An answer that doesn't fit CBMC's exit code is an error."""
    fakes.safety = answer or " "
    with pytest.raises(EngineAnswerError):
        measure(target, unwind=9)


@pytest.mark.parametrize(
    "formula",
    [
        "",
        MAPS,
        FORMULA.replace("cnf 9 2", "cnf 9 3"),
        FORMULA.replace("-3 4 0", "-3 4"),
        FORMULA.replace("p cnf 9 2", "p cnf 9 2\np cnf 9 2"),
        FORMULA.replace("lm_o1!0@1#2", "lm_o1!0@1#1"),
        FORMULA.replace("lm_o1!", "lm_o2!"),
        FORMULA.replace("TRUE TRUE TRUE", "TRUE TRUE"),
    ],
)
def test_incomplete_formula(fakes: Fakes, target: Harness, formula: str) -> None:
    """A formula that lacks a clause or an output bit is never counted."""
    fakes.formula = formula
    with pytest.raises(EngineAnswerError, match="formula"):
        measure(target, unwind=9)
    assert fakes.commands[-1][0] == "cbmc"


@pytest.mark.parametrize("answer", ["", "0", "9", "5\nc s exact arb int 5", "5.5", "1e3"])
def test_bad_count(fakes: Fakes, target: Harness, answer: str) -> None:
    """A missing, double or impossible count is an error, never a number."""
    fakes.ganak = f"c s exact arb int {answer}\n"
    with pytest.raises(EngineAnswerError, match="Ganak gave no usable count"):
        measure(target, unwind=9)


@pytest.mark.parametrize("answer", ["", "s mc 0\n", "s mc 15\n"])
def test_bad_estimate(fakes: Fakes, target: Harness, answer: str) -> None:
    """The same goes for an estimate."""
    fakes.ganak, fakes.approxmc = None, answer
    with pytest.raises(EngineAnswerError, match="ApproxMC gave no usable count"):
        measure(target, unwind=9)


@pytest.mark.usefixtures("fakes")
def test_no_compiler(monkeypatch: pytest.MonkeyPatch, target: Harness) -> None:
    """CBMC can't read C without gcc, so this is said before anything runs."""
    monkeypatch.setattr("shutil.which", lambda _: None)
    with pytest.raises(EngineNotFoundError, match="gcc was not found"):
        measure(target, unwind=9)


def test_every_error_is_an_engine_error() -> None:
    """Callers can catch one type for every engine problem."""
    assert issubclass(EngineAnswerError, EngineError)
    assert not issubclass(RefusedError, EngineError)
