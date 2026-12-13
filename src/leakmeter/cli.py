"""The leakmeter command."""

import argparse
from collections.abc import Sequence

from leakmeter import __version__


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command and return its exit code."""
    parser = argparse.ArgumentParser(
        prog="leakmeter",
        description="Measure how many bits of a secret a C function leaks.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    parser.parse_args(argv)
    parser.print_help()
    return 0
