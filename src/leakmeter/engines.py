"""Find CBMC, Ganak and ApproxMC, and run them with a time limit."""

import contextlib
import os
import shutil
import signal
import subprocess
import sys
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

VERSION_TIMEOUT = 30.0


class EngineError(Exception):
    """An engine could not be used."""


class EngineNotFoundError(EngineError):
    """No usable copy of an engine was found."""


class EngineTimeoutError(EngineError):
    """An engine ran out of time and was stopped."""


class EngineFailedError(EngineError):
    """An engine could not start, or ended with an exit code that means failure."""


@dataclass(frozen=True)
class Engine:
    """One engine, in the only version leakmeter was tested with."""

    name: str
    version: str
    marker: str
    """The start of a line that only this version prints for --version."""
    file: str
    """Where the program is inside its own download folder."""

    @property
    def variable(self) -> str:
        """The environment variable with a path set by the user."""
        return f"LEAKMETER_{self.name.upper()}"

    @property
    def download(self) -> Path:
        """Where leakmeter keeps its own copy."""
        return home() / "engines" / f"{self.name}-{self.version}" / self.file


# Ganak and ApproxMC print the commit they were built from, not a version. These
# are the commits of their release tags.
ENGINES: Mapping[str, Engine] = {
    engine.name: engine
    for engine in (
        Engine("cbmc", "6.11.0", "6.11.0 (cbmc-6.11.0)", "usr/bin/cbmc"),
        Engine(
            "ganak",
            "2.10.1",
            "c o Ganak SHA1: 52dee44282b25a52a740639cab8c0f48c8acc5ca",
            "ganak",
        ),
        Engine(
            "approxmc",
            "4.4.2",
            "c o ApproxMC SHA1: f49ca91950128397c55104219449f6b8454b1a6e",
            "approxmc",
        ),
    )
}


def home() -> Path:
    """Return the folder where leakmeter keeps its own files."""
    if folder := os.environ.get("LEAKMETER_HOME"):
        return Path(folder)
    if folder := os.environ.get("XDG_DATA_HOME"):
        return Path(folder) / "leakmeter"
    return Path.home() / ".local" / "share" / "leakmeter"


def find(name: str) -> Path:
    """Return the path of a usable engine.

    Looks at the path the user set, then the system path, then leakmeter's own
    copy. A bad path set by the user is an error. It is never replaced silently.
    """
    engine = ENGINES[name]
    if chosen := os.environ.get(engine.variable):
        if problem := _problem(engine, Path(chosen)):
            message = f"{engine.variable} is set, but {chosen} {problem}"
            raise EngineNotFoundError(message)
        return Path(chosen).absolute()

    reasons = []
    candidates = [engine.download]
    if installed := shutil.which(name):
        candidates.insert(0, Path(installed))
    else:
        reasons.append("it is not on the system path")
    for path in candidates:
        problem = _problem(engine, path)
        if problem is None:
            return path.absolute()
        reasons.append(f"{path} {problem}")
    message = f"{name} {engine.version} was not found: {'; '.join(reasons)}"
    raise EngineNotFoundError(message)


def _problem(engine: Engine, path: Path) -> str | None:
    """Say why a program can't be used, or return None if it can."""
    if not path.is_file():
        return "does not exist"
    try:
        output = run([path, "--version"], timeout=VERSION_TIMEOUT).stdout
    except EngineError as error:
        return f"does not work: {error}"
    if not any(line.startswith(engine.marker) for line in output.splitlines()):
        return f"is not version {engine.version}"
    return None


def run(
    command: Sequence[str | Path], *, timeout: float, ok: Collection[int] = (0,)
) -> subprocess.CompletedProcess[str]:
    """Run an engine and return its exit code and output.

    The command is a list of arguments and never goes through a shell. When time
    runs out, the engine and every program it started are stopped.
    """
    arguments = [str(part) for part in command]
    name = Path(arguments[0]).name
    try:
        process = subprocess.Popen(  # noqa: S603 -- no shell, and callers pass a found engine
            arguments,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            encoding="utf-8",
            errors="replace",
            start_new_session=True,
        )
    except OSError as error:
        message = f"{name} could not start: {error}"
        raise EngineFailedError(message) from error
    with process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except BaseException as error:  # also Ctrl+C, which the engine does not see
            _stop(process)
            if isinstance(error, subprocess.TimeoutExpired):
                message = f"{name} ran longer than {timeout:g} s"
                raise EngineTimeoutError(message) from None
            raise
    if process.returncode not in ok:
        message = f"{name} ended with exit code {process.returncode}\n{(stdout + stderr)[-2000:]}"
        raise EngineFailedError(message)
    return subprocess.CompletedProcess(arguments, process.returncode, stdout, stderr)


def _stop(process: subprocess.Popen[str]) -> None:
    """Stop a program and everything it started. CBMC, for example, starts gcc."""
    if sys.platform == "win32":
        process.kill()
    else:
        # The program leads its own process group, so this can't hit leakmeter.
        # The errors mean that everything in the group has just ended by itself.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)
    process.communicate()
