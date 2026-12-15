"""Fake engines for the tests."""

import sys
from pathlib import Path

from leakmeter.engines import ENGINES

GOOD = {name: f"first line\n{engine.marker} more\n" for name, engine in ENGINES.items()}


def add(path: Path, text: str) -> Path:
    """Create a fake engine that prints a text."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def on_path(tmp_path: Path, name: str) -> Path:
    """Return where a fake on the system path goes."""
    return tmp_path / "path" / (f"{name}.EXE" if sys.platform == "win32" else name)
