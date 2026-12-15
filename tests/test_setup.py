"""Tests for downloading engines. They use small fake packages, not the network."""

import hashlib
import io
import tarfile
import urllib.request
from dataclasses import replace
from pathlib import Path

import pytest

from leakmeter import setup
from leakmeter.cli import main
from leakmeter.engines import ENGINES
from leakmeter.setup import DOWNLOADS, SetupError, install

from fakes import GOOD, add

pytestmark = pytest.mark.usefixtures("clean", "fake", "packages")


def tar(files: dict[str, str]) -> bytes:
    """Build a .tar.gz file."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        for name, text in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(text.encode())
            archive.addfile(info, io.BytesIO(text.encode()))
    return buffer.getvalue()


def deb(*parts: tuple[str, bytes]) -> bytes:
    """Build a Debian package. Odd sizes get one byte of padding."""
    result = b"!<arch>\n"
    for name, data in parts:
        result += f"{name:<16}{0:<12}{0:<6}{0:<6}{100644:<8}{len(data):<10}`\n".encode()
        result += data + b"\n" * (len(data) % 2)
    return result


def publish(monkeypatch: pytest.MonkeyPatch, name: str, content: bytes) -> None:
    """Make a fake package the expected download for an engine."""
    expected = replace(
        DOWNLOADS[name], size=len(content), sha256=hashlib.sha256(content).hexdigest()
    )
    monkeypatch.setitem(setup.DOWNLOADS, name, expected)
    serve(monkeypatch, name, content)


def serve(monkeypatch: pytest.MonkeyPatch, name: str, content: bytes) -> None:
    """Answer requests for one engine with this content."""
    url, real = DOWNLOADS[name].url, urllib.request.urlopen

    def answer(request: urllib.request.Request, *, timeout: float) -> object:
        if request.full_url == url:
            return io.BytesIO(content)
        return real(request, timeout=timeout)

    monkeypatch.setattr(urllib.request, "urlopen", answer)


@pytest.fixture
def packages(monkeypatch: pytest.MonkeyPatch) -> None:
    """Serve a good fake package for each engine, and no network."""

    def offline(request: urllib.request.Request, *, timeout: float) -> object:
        message = f"no network in tests: {request.full_url} {timeout}"
        raise OSError(message)

    monkeypatch.setattr(urllib.request, "urlopen", offline)
    monkeypatch.setattr(setup, "unsupported", lambda: None)
    data = tar({"./usr/bin/cbmc": GOOD["cbmc"], "../../evil": "x"})
    parts = (("debian-binary", b"2.0"), ("control.tar.gz", b"abc"), ("data.tar.gz", data))
    publish(monkeypatch, "cbmc", deb(*parts))
    publish(monkeypatch, "ganak", tar({"ganak": GOOD["ganak"], "lib/other": "x"}))
    publish(monkeypatch, "approxmc", tar({"./approxmc": GOOD["approxmc"]}))


def files(folder: Path) -> list[str]:
    """List every file below a folder."""
    return sorted(str(p.relative_to(folder).as_posix()) for p in folder.rglob("*") if p.is_file())


def test_setup_downloads_only_the_programs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One file per engine is written, and nothing else from the packages."""
    assert main(["setup", "--yes"]) == 0
    assert "All engines are ready." in capsys.readouterr().out
    expected = ["approxmc-4.4.2/approxmc", "cbmc-6.11.0/cbmc", "ganak-2.10.1/ganak"]
    assert files(tmp_path) == [f"home/engines/{name}" for name in expected]
    # The second run finds them and asks nothing.
    assert main(["setup"]) == 0


@pytest.mark.parametrize(
    ("answer", "code"), [("y", 0), (" YES ", 0), ("", 1), ("n", 1), ("yep", 1), (None, 1)]
)
def test_setup_asks_first(
    answer: str | None, code: int, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a clear yes starts a download. No terminal means no."""

    def reply(_: str) -> str:
        if answer is None:
            raise EOFError
        return answer

    monkeypatch.setattr("builtins.input", reply)
    assert main(["setup"]) == code
    assert bool(files(tmp_path)) == (code == 0)


def test_setup_lists_the_files_before_asking(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The user sees every address and the folder before the question."""
    seen = []

    def reply(_: str) -> str:
        seen.append(capsys.readouterr().out)
        return "n"

    monkeypatch.setattr("builtins.input", reply)
    assert main(["setup"]) == 1
    assert all(download.url in seen[0] for download in DOWNLOADS.values())
    assert str(ENGINES["cbmc"].download.parent.parent) in seen[0]


@pytest.mark.parametrize("change", ["longer", "shorter", "same size"])
def test_wrong_file_is_never_used(
    change: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A changed file stops the setup, and nothing is kept."""
    good = tar({"ganak": GOOD["ganak"]})
    publish(monkeypatch, "ganak", good)
    bad = {"longer": good + b"x", "shorter": good[:-1], "same size": good[:-1] + b"x"}[change]
    serve(monkeypatch, "ganak", bad)
    assert main(["setup", "--yes"]) == 1
    assert "not the expected one" in capsys.readouterr().out
    assert files(tmp_path) == ["home/engines/cbmc-6.11.0/cbmc"]


def test_program_that_does_not_run_is_not_kept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On an old system CBMC can't start. The error says what it needs."""
    publish(monkeypatch, "cbmc", deb(("data.tar.gz", tar({"./usr/bin/cbmc": "broken"}))))
    with pytest.raises(SetupError, match=r"does not work: exit code 1\n.*glibc 2\.38"):
        install("cbmc")
    publish(monkeypatch, "ganak", tar({"ganak": "other version"}))
    with pytest.raises(SetupError, match=r"is not version 2\.10\.1$"):
        install("ganak")
    assert files(tmp_path) == []


def test_package_without_the_program(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A package with other contents is an error."""
    publish(monkeypatch, "ganak", tar({"other": "x"}))
    with pytest.raises(SetupError, match="ganak is missing"):
        install("ganak")
    publish(monkeypatch, "cbmc", deb(("control.tar.gz", b"x")))
    with pytest.raises(SetupError, match=r"data\.tar\.gz is missing"):
        install("cbmc")
    publish(monkeypatch, "ganak", b"not an archive")
    with pytest.raises(SetupError, match="could not be downloaded"):
        install("ganak")
    assert files(tmp_path) == []


def test_bad_path_from_the_user_blocks_setup(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A download would not be used while the path is set, so setup says to fix it."""
    monkeypatch.setenv("LEAKMETER_GANAK", str(tmp_path / "missing"))
    assert main(["setup", "--yes"]) == 1
    output = capsys.readouterr().out
    assert "Fix LEAKMETER_GANAK or remove it." in output
    assert "All engines are ready." not in output
    assert not ENGINES["ganak"].download.exists()


@pytest.mark.parametrize(
    ("system", "machine", "advice"),
    [
        ("linux", "x86_64", None),
        ("linux", "aarch64", "Linux on x86-64 only"),
        ("darwin", "x86_64", "Linux on x86-64 only"),
        ("win32", "AMD64", "inside WSL"),
    ],
)
def test_supported_systems(
    system: str, machine: str, advice: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only Linux on x86-64 has native downloads."""
    monkeypatch.undo()
    monkeypatch.setattr("sys.platform", system)
    monkeypatch.setattr("platform.machine", lambda: machine)
    reason = setup.unsupported()
    monkeypatch.undo()
    assert reason is None if advice is None else advice in str(reason)


def test_unsupported_system_downloads_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Even --yes does not download a program that can't run here."""
    monkeypatch.setattr(setup, "unsupported", lambda: "Not here.")
    add(ENGINES["cbmc"].download, GOOD["cbmc"])
    assert main(["setup", "--yes"]) == 1
    assert "Not here." in capsys.readouterr().out
    assert files(tmp_path) == ["home/engines/cbmc-6.11.0/cbmc"]
