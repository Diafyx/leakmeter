"""The leakmeter command."""

import argparse
import os
from collections.abc import Sequence

from leakmeter import __version__, setup
from leakmeter.engines import ENGINES, EngineNotFoundError, find, home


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
    arguments = parser.parse_args(argv)
    if arguments.command == "setup":
        return _setup(yes=arguments.yes)
    parser.print_help()
    return 0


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
