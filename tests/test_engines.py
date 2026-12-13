"""Tests for finding and running engines. They need no real engine."""

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from leakmeter import engines
from leakmeter.engines import ENGINES, find, run

GOOD = {name: f"first line\n{engine.marker} more\n" for name, engine in ENGINES.items()}


@pytest.fixture(autouse=True)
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


def add(path: Path, text: str) -> Path:
    """Create a fake engine that prints a text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def on_path(tmp_path: Path, name: str) -> Path:
    """Return where a fake on the system path goes."""
    return tmp_path / "path" / (f"{name}.EXE" if sys.platform == "win32" else name)


@pytest.mark.usefixtures("fake")
@pytest.mark.parametrize("name", ENGINES)
def test_search_order(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The user's path wins, then the system path, then leakmeter's own copy."""
    own = add(ENGINES[name].download, GOOD[name])
    assert find(name) == own
    installed = add(on_path(tmp_path, name), GOOD[name])
    assert find(name) == installed
    chosen = add(tmp_path / "chosen", GOOD[name])
    monkeypatch.setenv(ENGINES[name].variable, str(chosen))
    assert find(name) == chosen


@pytest.mark.usefixtures("fake")
def test_wrong_version_on_the_path_is_skipped(tmp_path: Path) -> None:
    """Another version on the system path does not hide leakmeter's own copy."""
    add(on_path(tmp_path, "cbmc"), "5.95.1 (cbmc-5.95.1)\n")
    own = add(ENGINES["cbmc"].download, GOOD["cbmc"])
    assert find("cbmc") == own


@pytest.mark.usefixtures("fake")
def test_not_found_lists_every_reason(tmp_path: Path) -> None:
    """The error says what was tried and why it was not used."""
    with pytest.raises(engines.EngineNotFoundError, match=r"not on the system path.*not exist"):
        find("ganak")
    add(on_path(tmp_path, "ganak"), "other\n")
    add(ENGINES["ganak"].download, "broken")
    with pytest.raises(
        engines.EngineNotFoundError, match=r"is not version 2\.10\.1.*does not work: exit code 1"
    ):
        find("ganak")


@pytest.mark.usefixtures("fake")
def test_bad_path_from_the_user_is_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path the user set is never replaced silently."""
    add(ENGINES["cbmc"].download, GOOD["cbmc"])
    monkeypatch.setenv("LEAKMETER_CBMC", str(tmp_path / "missing"))
    with pytest.raises(engines.EngineNotFoundError, match=r"LEAKMETER_CBMC is set.*does not exist"):
        find("cbmc")


def test_home_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """LEAKMETER_HOME wins, then XDG_DATA_HOME, then the user's home."""
    assert engines.home() == tmp_path / "home"
    monkeypatch.delenv("LEAKMETER_HOME")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert engines.home() == tmp_path / "leakmeter"
    monkeypatch.delenv("XDG_DATA_HOME")
    assert engines.home() == Path.home() / ".local" / "share" / "leakmeter"


def test_run_returns_code_and_output() -> None:
    """Arguments reach the program unchanged, with no shell in between."""
    code = "import sys; print(sys.argv[1]); print('note', file=sys.stderr); sys.exit(10)"
    result = run([sys.executable, "-c", code, "a b; $HOME 'x'"], timeout=30, ok=(0, 10))
    assert (result.returncode, result.stdout, result.stderr) == (10, "a b; $HOME 'x'\n", "note\n")


def test_run_reports_failure(tmp_path: Path) -> None:
    """An unexpected exit code or a missing program is an error, with the output."""
    with pytest.raises(engines.EngineFailedError, match=r"exit code 3\nwhy"):
        run([sys.executable, "-c", "print('why'); raise SystemExit(3)"], timeout=30)
    with pytest.raises(engines.EngineFailedError, match="could not start"):
        run([tmp_path / "missing"], timeout=30)


def test_run_stops_a_slow_program() -> None:
    """The time limit ends the program, not only the wait for it."""
    start = time.monotonic()
    with pytest.raises(engines.EngineTimeoutError, match=r"ran longer than 0\.5 s"):
        run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.5)
    assert time.monotonic() - start < 30


@pytest.mark.skipif(sys.platform == "win32", reason="engines do not run directly on Windows")
def test_timeout_also_stops_child_programs(tmp_path: Path) -> None:
    """CBMC starts gcc, so stopping only the first program is not enough."""
    pid_file = tmp_path / "pid"
    code = (
        "import pathlib, subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        "pathlib.Path(sys.argv[1]).write_text(str(child.pid))\n"
        "time.sleep(60)\n"
    )
    with pytest.raises(engines.EngineTimeoutError):
        run([sys.executable, "-c", code, pid_file], timeout=5)
    child = int(pid_file.read_text())
    for _ in range(100):
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.1)
    pytest.fail("the child program is still running")


def test_interrupt_stops_the_program(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ctrl+C stops the engine too, and is passed on."""
    stopped = []
    real = subprocess.Popen.communicate

    def interrupted(process: subprocess.Popen[str], timeout: float | None = None) -> object:
        if timeout is not None:
            raise KeyboardInterrupt
        stopped.append(process)
        return real(process)

    monkeypatch.setattr(subprocess.Popen, "communicate", interrupted)
    with pytest.raises(KeyboardInterrupt):
        run([sys.executable, "-c", "import time; time.sleep(60)"], timeout=30)
    assert stopped[0].returncode != 0
