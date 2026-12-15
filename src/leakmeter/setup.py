"""Download the engines from their GitHub releases."""

import hashlib
import io
import os
import platform
import sys
import tarfile
import tempfile
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from leakmeter.engines import ENGINES, Engine, problem

NETWORK_TIMEOUT = 60.0
CHUNK = 1 << 20


class SetupError(Exception):
    """An engine could not be downloaded."""


@dataclass(frozen=True)
class Download:
    """One release file. Only the program itself is taken out of it."""

    url: str
    size: int
    sha256: str
    program: str


# Linux x86-64. The checksums match the ones GitHub publishes for these files.
DOWNLOADS: Mapping[str, Download] = {
    "cbmc": Download(
        "https://github.com/diffblue/cbmc/releases/download/cbmc-6.11.0/"
        "ubuntu-24.04-cbmc-6.11.0-Linux.deb",
        73_477_756,
        "b3721aa541038384d7801ea3aeabbcddc3e8845ac8f1cbff637cf8dec7481ac8",
        "./usr/bin/cbmc",
    ),
    "ganak": Download(
        "https://github.com/meelgroup/ganak/releases/download/release/v2.10.1/"
        "ganak-v2.10.1-linux-amd64.tar.gz",
        38_722_672,
        "9617bb3e9ddccb50169ee53f5565dcbb76c6fc31d420376d40e1a88861e1a63f",
        "ganak",
    ),
    "approxmc": Download(
        "https://github.com/meelgroup/approxmc/releases/download/release/v4.4.2/"
        "approxmc-v4.4.2-linux-amd64.tar.gz",
        4_799_741,
        "6fb745299a9d60abec1645b249dba145108d052f0f78b543e0505b5bf1d1365e",
        "./approxmc",
    ),
}


def unsupported() -> str | None:
    """Say why this system has no download, or return None if it has one."""
    if sys.platform == "linux" and platform.machine() == "x86_64":
        return None
    advice = " Run leakmeter inside WSL instead." if sys.platform == "win32" else ""
    return f"The engine downloads are for Linux on x86-64 only.{advice}"


def install(name: str) -> Path:
    """Download one engine, check it, and return the path of the program.

    The program goes to its final place only after its checksum matched and it
    ran. Until then everything is in a temporary folder that is always removed.
    """
    engine = ENGINES[name]
    download = DOWNLOADS[name]
    target = engine.download
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="download-", dir=target.parent) as folder:
            archive = Path(folder) / "archive"
            _fetch(download, archive)
            program = Path(folder) / name
            _unpack(archive, download.program, program)
            program.chmod(0o755)
            _check(engine, program)
            program.replace(target)
    except (OSError, EOFError, tarfile.TarError) as error:
        message = f"{name} could not be downloaded: {error}"
        raise SetupError(message) from error
    return target


def _fetch(download: Download, path: Path) -> None:
    """Save a file, and stop if it is not exactly the one we expect."""
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(download.url, headers={"User-Agent": "leakmeter"})  # noqa: S310 -- fixed https address
    with (
        urllib.request.urlopen(request, timeout=NETWORK_TIMEOUT) as response,  # noqa: S310
        path.open("wb") as file,
    ):
        while size <= download.size and (chunk := response.read(CHUNK)):
            file.write(chunk)
            digest.update(chunk)
            size += len(chunk)
    if size != download.size or digest.hexdigest() != download.sha256:
        message = f"the file from {download.url} is not the expected one, so it was not used"
        raise SetupError(message)


def _unpack(archive: Path, member: str, program: Path) -> None:
    """Copy one program out of a .deb or .tar.gz file. Nothing else is written."""
    with archive.open("rb") as file:
        data: BinaryIO = _deb_data(file) if file.read(8) == b"!<arch>\n" else file
        data.seek(0)
        with tarfile.open(fileobj=data, mode="r:gz") as tar:
            try:
                source = tar.extractfile(member)
            except KeyError:
                source = None
            if source is None:
                message = f"{member} is missing in the downloaded file"
                raise SetupError(message)
            with source, program.open("wb") as target:
                while chunk := source.read(CHUNK):
                    target.write(chunk)


def _deb_data(file: BinaryIO) -> BinaryIO:
    """Return the files inside a Debian package, which is an `ar` archive.

    Each part has a 60-byte header. The name is in the first 16 bytes and the
    size in bytes 48 to 58. Parts start at even positions.
    """
    while len(header := file.read(60)) == 60:  # noqa: PLR2004 -- explained above
        size = int(header[48:58])
        if header[:16].rstrip(b" /") == b"data.tar.gz":
            return io.BytesIO(file.read(size))
        file.seek(size + size % 2, os.SEEK_CUR)
    message = "data.tar.gz is missing in the downloaded package"
    raise SetupError(message)


def _check(engine: Engine, program: Path) -> None:
    """Run the program once. It may need a newer system than this one."""
    if reason := problem(engine, program):
        message = f"{engine.name} was downloaded, but it {reason}"
        if engine.name == "cbmc":
            message += "\nCBMC needs glibc 2.38 or newer, for example Ubuntu 24.04 or Debian 13."
        raise SetupError(message)
