"""Tests for the leakmeter command."""

import io
import json
import sys
from importlib.metadata import version
from pathlib import Path

import pytest

from leakmeter import cli
from leakmeter.cli import main
from leakmeter.engines import EngineNotFoundError, EngineTimeoutError
from leakmeter.harness import Harness
from leakmeter.measure import RefusedError, Result

LOGIN = str(Path(__file__).parents[1] / "examples" / "login" / "harness.c")


def test_version_matches_the_package(capsys: pytest.CaptureFixture[str]) -> None:
    """--version prints the version of the installed package."""
    with pytest.raises(SystemExit) as stop:
        main(["--version"])
    assert stop.value.code == 0
    assert capsys.readouterr().out == f"leakmeter {version('leakmeter')}\n"


def test_no_arguments_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    """Without arguments the command explains itself."""
    assert main([]) == 0
    assert "usage: leakmeter" in capsys.readouterr().out


def test_unknown_argument_is_an_error(capsys: pytest.CaptureFixture[str]) -> None:
    """A typo gives exit code 2, so scripts notice it."""
    with pytest.raises(SystemExit) as stop:
        main(["--nope"])
    assert stop.value.code == 2
    assert "--nope" in capsys.readouterr().err


class FakeMeasure:
    """Stands in for measure.measure and remembers how it was called."""

    def __init__(self) -> None:
        """Start with the answer for the login example."""
        self.answer: Result | BaseException = Result(3, 3, 3, 1.0, exact=True, same_output=True)
        self.options: dict[str, object] = {}

    def __call__(self, target: Harness, **options: object) -> Result:
        """Return the answer, or raise it."""
        assert target.obs_bytes == 1
        self.options = options
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


@pytest.fixture
def fake_measure(monkeypatch: pytest.MonkeyPatch) -> FakeMeasure:
    """Measure nothing."""
    fake = FakeMeasure()
    monkeypatch.setattr(cli, "measure", fake)
    return fake


def test_measure_defaults(fake_measure: FakeMeasure, capsys: pytest.CaptureFixture[str]) -> None:
    """Without options the user's code does not run."""
    assert main(["measure", LOGIN]) == 0
    assert fake_measure.options == {
        "unwind": 20,
        "defines": (),
        "timeout": 60.0,
        "allow_run": False,
    }
    out, err = capsys.readouterr()
    assert out.startswith("Leak                   1.58 bits per call (3 outcomes), proven\n")
    assert not err


def test_measure_options(fake_measure: FakeMeasure, capsys: pytest.CaptureFixture[str]) -> None:
    """Every option arrives."""
    options = ["--loop-bound", "9", "--timeout", "1.5", "--allow-run", "--json"]
    assert main(["measure", LOGIN, "-D", "A", "-DB=x y", *options]) == 0
    assert fake_measure.options == {
        "unwind": 9,
        "defines": ("A", "B=x y"),
        "timeout": 1.5,
        "allow_run": True,
    }
    report = json.loads(capsys.readouterr().out)
    assert (report["label"], report["outcomes"], report["loop_bound"]) == ("proven", 3, 9)


@pytest.mark.parametrize(
    "wrong",
    [
        ["--allow"],  # agreeing to run code must be spelled out
        ["--loop-bound", "0"],
        ["--loop-bound", "-1"],
        ["--loop-bound", "1.5"],
        ["--timeout", "0"],
        ["--timeout", "nan"],
        ["--timeout", "inf"],
        ["--timeout", "soon"],
        ["-D", "1A"],
        ["-D", "A B"],
        ["-D", "A=1\n#define B"],
    ],
)
def test_wrong_options(fake_measure: FakeMeasure, wrong: list[str]) -> None:
    """A wrong option gives exit code 2, and nothing is measured."""
    with pytest.raises(SystemExit) as stop:
        main(["measure", LOGIN, *wrong])
    assert stop.value.code == 2
    assert not fake_measure.options


@pytest.mark.parametrize(
    ("answer", "code", "reason"),
    [
        (RefusedError("a loop is too long"), 3, "a loop is too long"),
        (EngineTimeoutError("ganak ran too long"), 1, "ganak ran too long"),
        (
            EngineNotFoundError("no cbmc"),
            1,
            "no cbmc\nRun `leakmeter setup` to see what is missing.",
        ),
        (OSError("disk full"), 1, "disk full"),
    ],
)
def test_no_number(
    fake_measure: FakeMeasure,
    capsys: pytest.CaptureFixture[str],
    answer: Exception,
    code: int,
    reason: str,
) -> None:
    """Refused and failed measurements have their own exit codes, and say why."""
    fake_measure.answer = answer
    label = "refused" if code == 3 else None
    assert main(["measure", LOGIN]) == code
    out, err = capsys.readouterr()
    if label:
        assert (out, err) == (f"Refused, because a number could be wrong:\n{reason}\n", "")
    else:
        assert (out, err) == ("", f"leakmeter: error: {reason}\n")

    assert main(["measure", LOGIN, "--json"]) == code
    out, err = capsys.readouterr()
    report = json.loads(out)
    assert (report["label"], report["reason"], report["bits"]) == (label, reason, None)
    assert not err


def test_missing_harness(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A wrong path is an error, not a refusal."""
    assert main(["measure", str(tmp_path / "no.c")]) == 1
    assert "can't be read" in capsys.readouterr().err


def test_interrupted(fake_measure: FakeMeasure, capsys: pytest.CaptureFixture[str]) -> None:
    """Ctrl+C ends with a short message."""
    fake_measure.answer = KeyboardInterrupt()
    assert main(["measure", LOGIN]) == 130
    assert capsys.readouterr().err == "\nStopped.\n"


def test_strange_text_is_escaped(
    fake_measure: FakeMeasure, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Text from the user's files can't control the terminal or stop the report."""
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="ascii", newline="\n"))
    fake_measure.answer = RefusedError("\x1b[2J\r\u00fc.c:\t4")
    assert main(["measure", LOGIN]) == 3
    sys.stdout.flush()
    assert raw.getvalue().endswith(b"wrong:\n\\x1b[2J\\r\\xfc.c:\t4\n")
