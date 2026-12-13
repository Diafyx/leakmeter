"""Tests for the leakmeter command."""

from importlib.metadata import version

import pytest

from leakmeter.cli import main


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
