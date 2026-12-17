"""The leakmeter command."""

import argparse
import math
import os
import re
import sys
from collections.abc import Sequence
from pathlib import Path

from leakmeter import __version__, harness, report, setup
from leakmeter.engines import ENGINES, EngineError, EngineNotFoundError, find, home
from leakmeter.harness import HarnessError
from leakmeter.measure import RefusedError, measure

# Exit codes. argparse uses 2 when the command line is wrong.
OK, ERROR, REFUSED = 0, 1, 3
INTERRUPTED = 130  # what shells use for Ctrl+C


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command and return its exit code."""
    parser = argparse.ArgumentParser(
        prog="leakmeter",
        description="Measure how many bits of a secret a C function leaks.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    commands = parser.add_subparsers(title="commands", dest="command")
    setup_parser = commands.add_parser(
        "setup",
        help="show the engines and download the missing ones",
        description="Show which engines were found, and download the missing ones if you agree.",
    )
    setup_parser.add_argument("--yes", action="store_true", help="download without asking")
    _add_measure(commands)
    arguments = parser.parse_args(argv)
    if arguments.command == "setup":
        return _setup(yes=arguments.yes)
    if arguments.command == "measure":
        return _measure(arguments)
    parser.print_help()
    return OK


def _add_measure(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """Describe the measure command."""
    parser = commands.add_parser(
        "measure",
        help="measure how many bits one harness leaks",
        description="Measure how many bits of the secret one call leaks. This can take minutes.",
        epilog="Exit codes: 0 measured, 1 error, 2 wrong command line, "
        "3 refused because a number could be wrong.",
        # Nobody should agree to run code through a shortened option.
        allow_abbrev=False,
    )
    parser.add_argument("harness", help="the C file that defines the secret and what is seen")
    parser.add_argument(
        "--loop-bound",
        type=_count,
        default=20,
        metavar="N",
        help="how far loops and recursion are followed (default: %(default)s). A loop that "
        "runs 20 times needs 21. If it is too low, the measurement is refused",
    )
    parser.add_argument(
        "-D",
        dest="defines",
        type=_macro,
        action="append",
        default=[],
        metavar="NAME[=VALUE]",
        help="define a C macro. Can be used more than once",
    )
    parser.add_argument(
        "--timeout",
        type=_seconds,
        default=60.0,
        metavar="SECONDS",
        help="time limit for each step (default: 60). A final estimate gets at least 300",
    )
    parser.add_argument(
        "--allow-run",
        action="store_true",
        help="also compile the code and run it on this computer for every secret of up to "
        "16 bits. Time, memory and files are limited, but this is not a sandbox",
    )
    parser.add_argument("--json", action="store_true", help="print JSON for other programs")


def _count(text: str) -> int:
    """Read a whole number above 0."""
    if not re.fullmatch(r"0*[1-9][0-9]{0,8}", text, re.ASCII):
        message = f"{text!r} is not a whole number from 1 to 999999999"
        raise argparse.ArgumentTypeError(message)
    return int(text)


def _seconds(text: str) -> float:
    """Read a time limit."""
    try:
        value = float(text)
    except ValueError:
        value = 0.0
    if not (math.isfinite(value) and value > 0):
        message = f"{text!r} is not a number of seconds above 0"
        raise argparse.ArgumentTypeError(message)
    return value


def _macro(text: str) -> str:
    """Read NAME or NAME=VALUE."""
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(=[^\r\n]*)?", text):
        message = f"{text!r} is not NAME or NAME=VALUE"
        raise argparse.ArgumentTypeError(message)
    return text


def _measure(arguments: argparse.Namespace) -> int:
    """Measure one harness and print the report."""
    request = report.Request(arguments.harness, arguments.loop_bound, tuple(arguments.defines))
    try:
        target = harness.load(Path(arguments.harness))
        result = measure(
            target,
            unwind=request.loop_bound,
            defines=request.defines,
            timeout=arguments.timeout,
            allow_run=arguments.allow_run,
        )
    except RefusedError as error:
        if arguments.json:
            print(report.failure_as_json(request, str(error), refused=True))
        else:
            _print(f"Refused, because a number could be wrong:\n{error}")
        return REFUSED
    except (HarnessError, EngineError, OSError) as error:
        reason = str(error)
        if isinstance(error, EngineNotFoundError):
            reason += "\nRun `leakmeter setup` to see what is missing."
        if arguments.json:
            print(report.failure_as_json(request, reason, refused=False))
        else:
            _print(f"leakmeter: error: {reason}", error=True)
        return ERROR
    except KeyboardInterrupt:
        print("\nStopped.", file=sys.stderr)
        return INTERRUPTED
    if arguments.json:
        print(report.as_json(request, result))
    else:
        _print(report.text(request, target.obs_bytes, result))
    return OK


def _print(text: str, *, error: bool = False) -> None:
    r"""Print text that can contain names and messages from the user's files.

    Control characters could change what the terminal shows, and some terminals
    can't show every letter. Both are printed as escapes, such as \x1b.
    """
    stream = sys.stderr if error else sys.stdout
    safe = "".join(
        c if c.isprintable() or c in "\n\t" else c.encode("unicode_escape").decode() for c in text
    )
    encoding = stream.encoding or "utf-8"
    print(safe.encode(encoding, "backslashreplace").decode(encoding), file=stream)


def _setup(*, yes: bool) -> int:
    """Return 0 if every engine is ready at the end, otherwise 1."""
    missing, blocked = _show_engines()
    if missing and not _download(missing, yes=yes):
        return 1
    if blocked:
        return 1
    print("\nAll engines are ready.")
    return 0


def _show_engines() -> tuple[list[str], bool]:
    """Print the state of each engine.

    Return the ones to download, and whether a bad path set by the user blocks
    another one. A download would not be used while that path is set.
    """
    missing = []
    blocked = False
    for name, engine in ENGINES.items():
        try:
            print(f"{name} {engine.version}: {find(name)}")
        except EngineNotFoundError as error:
            print(error)
            if os.environ.get(engine.variable):
                print(f"  Fix {engine.variable} or remove it.")
                blocked = True
            else:
                missing.append(name)
    return missing, blocked


def _download(names: list[str], *, yes: bool) -> bool:
    """Ask, then download. Return True if every engine was installed."""
    if reason := setup.unsupported():
        print(f"\n{reason}")
        return False
    print(f"\nThese files can be downloaded into {home() / 'engines'}:")
    for name in names:
        download = setup.DOWNLOADS[name]
        print(f"  {download.size / 1e6:.0f} MB  {download.url}")
    if not yes and not _agreed():
        print("Nothing was downloaded.")
        return False
    try:
        for name in names:
            print(f"Downloading {name}, {setup.DOWNLOADS[name].size / 1e6:.0f} MB", flush=True)
            print(f"  {setup.install(name)}")
    except setup.SetupError as error:
        print(f"  {error}")
        return False
    return True


def _agreed() -> bool:
    """Ask before downloading. No answer means no."""
    try:
        return input("Download them? [y/N] ").strip().lower() in {"y", "yes"}
    except EOFError:
        print()
        return False
