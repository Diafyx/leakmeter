"""Measure how many different outputs a secret can cause.

CBMC first proves that a count will be valid. Then it writes the function as a
logic formula, and Ganak counts the outputs in it. ApproxMC gives an estimate if
Ganak runs out of time. This module never runs the user's code.
"""

import json
import math
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from leakmeter import harness
from leakmeter.engines import (
    EngineError,
    EngineNotFoundError,
    EngineTimeoutError,
    find,
    run,
)
from leakmeter.harness import Harness

# ApproxMC's answer is at most 1 + EPSILON times too high or too low, except
# with a chance of DELTA.
EPSILON = Fraction(4, 5)
DELTA = 0.01
# ApproxMC is the last resort, so it gets more time.
ESTIMATE_TIMEOUT = 300.0

# CBMC's exit codes when every check holds, and when at least one fails.
_HOLDS, _FAILS = 0, 10
# Both counters use these exit codes when they finish.
_COUNTED = (0, 10, 20)
_BYTE = 8


class RefusedError(Exception):
    """A count could be wrong, so there is no number. The message says why."""


class EngineAnswerError(EngineError):
    """An engine finished, but its answer is incomplete or makes no sense."""


@dataclass(frozen=True)
class Result:
    """How many different outputs a secret can cause."""

    outcomes: int
    low: int
    high: int
    confidence: float
    """The chance that the true number is from low to high. 1 means certain."""

    exact: bool
    """The count came from Ganak, not from ApproxMC."""

    same_output: bool
    """CBMC proved that the same secret always gives the same output.

    If not, the proof ran out of time. Something else may then cause some of the
    outcomes, so the secret alone may cause fewer, down to 1.
    """

    @property
    def label(self) -> str:
        """Return "proven" or "estimated"."""
        return "proven" if self.exact and self.same_output else "estimated"

    @property
    def bits(self) -> float:
        """The most that one call can leak."""
        return math.log2(self.outcomes)


@dataclass(frozen=True)
class _Formula:
    """A formula that is ready for the counters."""

    path: Path
    most: int
    """No count can be higher than this."""


def measure(
    target: Harness, *, unwind: int, defines: Sequence[str] = (), timeout: float = 60.0
) -> Result:
    """Count the outputs of a harness.

    unwind is CBMC's loop bound, defines are macros such as "SIZE=4", and timeout
    is the time limit in seconds for each engine run.

    Raises RefusedError if a check fails, and EngineError if an engine can't
    give a full answer. There is never a number in those cases.
    """
    if shutil.which("gcc") is None:
        message = "gcc was not found. CBMC needs it to read C files"
        raise EngineNotFoundError(message)
    program, ganak, approxmc = find("cbmc"), find("ganak"), find("approxmc")
    with tempfile.TemporaryDirectory(prefix="leakmeter-") as name:
        folder = Path(name)
        programs = harness.build(target, folder)
        options = [*(f"-D{define}" for define in defines), "--unwind", str(unwind)]
        cbmc = _Cbmc((program, *options), folder, unwind, timeout)

        cbmc.refuse_assembly(programs.safety)
        cbmc.prove(programs.safety, "--unwinding-assertions", "--no-self-loops-to-assumptions")
        if not cbmc.failures(programs.count, "--no-standard-checks"):
            message = "lm_valid accepts no secret, so there is nothing to measure"
            raise RefusedError(message)
        try:
            cbmc.prove(programs.same_output, "--no-standard-checks")
            same_output = True
        except EngineTimeoutError:
            same_output = False

        formula = cbmc.formula(programs.count, target.obs_bytes)
        try:
            count = _exact(ganak, formula, timeout)
            low, high, confidence, exact = count, count, 1.0, True
        except EngineTimeoutError:
            estimate = _estimate(approxmc, formula, max(timeout, ESTIMATE_TIMEOUT))
            low = math.ceil(estimate / (1 + EPSILON))
            high = min(math.floor(estimate * (1 + EPSILON)), formula.most)
            count = min(estimate, high)
            confidence, exact = 1 - DELTA, False
    return Result(count, low if same_output else 1, high, confidence, exact, same_output)


@dataclass(frozen=True)
class _Cbmc:
    """CBMC with the options that stay the same for one measurement."""

    command: tuple[str | Path, ...]
    folder: Path
    unwind: int
    timeout: float

    def refuse_assembly(self, program: Path) -> None:
        """Refuse a function that uses assembly code, which CBMC skips silently.

        An empty one, asm("" : ...), is fine. Constant-time code often uses it to
        hold back the compiler.
        """
        # This is the first CBMC run, so it also reports code that doesn't compile.
        symbols = self._run(program, "--show-symbol-table").stdout
        listing = ("--drop-unused-functions", "--list-goto-functions")
        used = set(re.findall(r"^(\S+) /\* ", self._run(program, *listing).stdout, re.MULTILINE))
        if "main" not in used:
            message = "CBMC did not list the functions of the program"
            raise EngineAnswerError(message)
        blocks = re.split(r"^Symbol\.+: ", symbols, flags=re.MULTILINE)[1:]
        found = {
            name
            for name, _, block in (block.partition("\n") for block in blocks)
            if name in used and re.search(r'\basm\("[^"]', block)
        }
        if found:
            message = "\n".join(
                f"{name}() uses assembly code, which CBMC skips" for name in sorted(found)
            )
            raise RefusedError(message)

    def prove(self, program: Path, *options: str) -> None:
        """Refuse the measurement if a check in the program can fail."""
        if reasons := self.failures(program, *options):
            raise RefusedError("\n".join(reasons))

    def failures(self, program: Path, *options: str) -> list[str]:
        """Return the checks that can fail, in plain words."""
        done = self._run(program, *options, "--json-ui")
        try:
            checks = [check for part in json.loads(done.stdout) for check in part.get("result", ())]
            failed = [self._explain(check) for check in checks if check["status"] != "SUCCESS"]
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            message = f"CBMC's answer can't be read: {error!r}"
            raise EngineAnswerError(message) from error
        if bool(failed) != (done.returncode == _FAILS):
            message = (
                f"CBMC ended with exit code {done.returncode}, but lists {len(failed)} failures"
            )
            raise EngineAnswerError(message)
        return list(dict.fromkeys(failed))

    def formula(self, program: Path, obs_bytes: int) -> _Formula:
        """Write the program as a formula that asks about the output bits only."""
        source, target = self.folder / "cbmc.cnf", self.folder / "count.cnf"
        self._run(program, "--no-standard-checks", "--dimacs", "--outfile", source)
        sizes: list[str] = []
        clauses = 0
        outputs: dict[int, list[str]] = {}
        with (
            source.open(encoding="utf-8", errors="replace") as lines,
            target.open("w", encoding="utf-8", newline="\n") as file,
        ):
            file.write("c t pmc\n")
            for line in lines:
                if line.startswith("c "):
                    # Version 2 of the variable is the one that gets the output.
                    if match := re.match(r"c main::1::lm_o(\d+)!0@1#2 (.+)", line):
                        outputs[int(match[1])] = match[2].split()
                elif line.startswith("p cnf "):
                    sizes += line.split()[2:]
                    file.write(line)
                elif line.strip():
                    clauses += line.endswith(" 0\n")
                    file.write(line)
            bits = [bit for byte in outputs.values() for bit in byte]
            show = sorted({abs(int(bit)) for bit in bits if bit not in {"TRUE", "FALSE"}})
            file.write(f"c p show {' '.join(map(str, [*show, 0]))}\n")

        if len(sizes) != 2 or int(sizes[1]) != clauses:  # noqa: PLR2004 -- variables, clauses
            message = "CBMC wrote an incomplete formula"
            raise EngineAnswerError(message)
        if sorted(outputs) != list(range(obs_bytes)) or len(bits) != _BYTE * obs_bytes:
            message = "CBMC's formula does not have every output bit"
            raise EngineAnswerError(message)
        return _Formula(target, 2 ** len(show))

    def _run(self, program: Path, *options: str | Path) -> subprocess.CompletedProcess[str]:
        command = [*self.command, *options, program]
        return run(command, timeout=self.timeout, ok=(_HOLDS, _FAILS))

    def _explain(self, check: dict[str, object]) -> str:
        """Say in plain words what one failed check means."""
        text = str(check["description"])
        place = check.get("sourceLocation")
        where = ""
        if isinstance(place, dict) and "file" in place:
            file = Path(str(place["file"]))
            if file.parent != self.folder:
                where = f"{file.name}:{place.get('line', '?')}: "
        if "unwinding assertion" in text:
            text = f"a loop or recursion can go past the loop bound of {self.unwind}"
        elif match := re.fullmatch(r"no body for callee (.+)", text):
            text = f"{match[1]}() has no source code here. Include its file, or write a stand-in"
        elif text == "same secret, same output":
            text = (
                "the same secret can give different outputs. The output must depend on nothing "
                "else, such as time, random numbers, unset memory or a variable that is only "
                "declared, and lm_observe must set every output byte"
            )
        return where + text


def _exact(ganak: Path, formula: _Formula, timeout: float) -> int:
    """Count the outputs. The answer has no chance of error because of --prob 0."""
    command: list[str | Path] = [ganak, "--mode", "0", "--prob", "0", formula.path]
    output = run(command, timeout=timeout, ok=_COUNTED).stdout
    return _number(r"^c s exact arb int (\d+)$", output, formula.most, "Ganak")


def _estimate(approxmc: Path, formula: _Formula, timeout: float) -> int:
    """Estimate the number of outputs."""
    accuracy: list[str | Path] = ["--epsilon", str(float(EPSILON)), "--delta", str(DELTA)]
    output = run([approxmc, *accuracy, formula.path], timeout=timeout, ok=_COUNTED).stdout
    # An estimate can be a little above the highest possible count, but not more.
    most = math.floor(formula.most * (1 + EPSILON))
    return _number(r"^s mc (\d+)$", output, most, "ApproxMC")


def _number(pattern: str, output: str, most: int, name: str) -> int:
    """Read the one number in a counter's output."""
    found = re.findall(pattern, output, re.MULTILINE)
    if len(found) != 1 or not 1 <= int(found[0]) <= most:
        message = f"{name} gave no usable count: {found}\n{output[-2000:]}"
        raise EngineAnswerError(message)
    return int(found[0])
