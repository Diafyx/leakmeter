"""Fixtures shared by the tests."""

import subprocess
from pathlib import Path

import pytest

from leakmeter import engines
from leakmeter.engines import ENGINES


@pytest.fixture
def clean(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Hide real engines, so each test sees only its own fake ones."""
    for engine in ENGINES.values():
        monkeypatch.delenv(engine.variable, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "path"))
    monkeypatch.setenv("PATHEXT", ".EXE")
    monkeypatch.setenv("LEAKMETER_HOME", str(tmp_path / "home"))


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make "running" a file return its text, so fakes work on every system."""

    def read(command: list[Path | str], *, timeout: float) -> object:
        program, argument = command
        assert timeout == engines.VERSION_TIMEOUT
        assert argument == "--version"
        text = Path(program).read_text(encoding="utf-8")
        if text == "broken":
            message = "exit code 1"
            raise engines.EngineFailedError(message)
        return subprocess.CompletedProcess([], 0, text, "")

    monkeypatch.setattr(engines, "run", read)
