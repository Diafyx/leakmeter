"""Tests for reading a harness and writing the programs."""

import re
import sys
from pathlib import Path

import pytest

from leakmeter.harness import Harness, HarnessError, build, load

GOOD = """\
#include "../src/login.c"
typedef uint8_t lm_secret_t;
#define LM_OBS_BYTES 2
int lm_valid(const lm_secret_t *s) { return *s < 10; }
void lm_observe(const lm_secret_t *s, uint8_t *obs) { obs[0] = login(*s); obs[1] = 0; }
"""


def save(folder: Path, text: str, name: str = "login.c") -> Path:
    """Write a harness and return its path."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding="utf-8")
    return path


def test_load(tmp_path: Path) -> None:
    """A complete harness is accepted."""
    path = save(tmp_path, GOOD)
    assert load(path) == Harness(path, 2)


def test_load_makes_the_path_absolute(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The programs are in another folder, so a relative path would not work."""
    save(tmp_path, GOOD)
    monkeypatch.chdir(tmp_path)
    assert load(Path("login.c")).path == Path.cwd() / "login.c"


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("typedef uint8_t lm_secret_t;", "typedef struct {\n  uint8_t b[16];\n} lm_secret_t;"),
        ("#define LM_OBS_BYTES 2", "  #  define LM_OBS_BYTES 2 /* a\nb */"),
        ("#define LM_OBS_BYTES 2", "#define LM_OBS_BYTES \\\n 2 // two"),
        ("#define LM_OBS_BYTES 2", "// #define LM_OBS_BYTES 9\n#define LM_OBS_BYTES 2"),
        ("int lm_valid(", "static int\nlm_valid ("),
        ('#include "../src/login.c"', '﻿#include "//not a comment"'),
    ],
)
def test_load_accepts_other_layouts(tmp_path: Path, old: str, new: str) -> None:
    """Comments, spaces and line breaks don't matter."""
    assert old in GOOD
    assert load(save(tmp_path, GOOD.replace(old, new))).obs_bytes == 2


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("lm_secret_t", "typedef uint8_t lm_secret_t;"),
        ("LM_OBS_BYTES", "#define LM_OBS_BYTES 2"),
        ("lm_valid", "int lm_valid(const lm_secret_t *s) { return *s < 10; }"),
        ("lm_observe", next(x for x in GOOD.splitlines() if x.startswith("void"))),
    ],
)
@pytest.mark.parametrize("instead", ["", "// {}", "/* {} */", 'const char *text = "{}";'])
def test_load_names_the_missing_part(tmp_path: Path, name: str, line: str, instead: str) -> None:
    """A part in a comment or a string does not count."""
    path = save(tmp_path, GOOD.replace(line, instead.format(line)))
    with pytest.raises(HarnessError) as error:
        load(path)
    first, *rest = str(error.value).splitlines()
    assert first == f"{path} does not define:"
    assert [x.split(",")[0].strip() for x in rest] == [name]


def test_load_wants_a_definition(tmp_path: Path) -> None:
    """A function that is only declared is missing."""
    text = re.sub(r"(int lm_valid\(.*?\)) \{.*", r"\1;", GOOD)
    with pytest.raises(HarnessError, match="lm_valid, for example"):
        load(save(tmp_path, text))


def test_load_explains_an_array_secret(tmp_path: Path) -> None:
    """C functions can't return an array, and the programs need one that does."""
    with pytest.raises(HarnessError, match="Put the array in a struct"):
        load(save(tmp_path, GOOD.replace("lm_secret_t;", "lm_secret_t[4];")))


@pytest.mark.parametrize(
    "value", ["", "0", "-1", "010", "0x10", "N", "sizeof(int)", "1025", "9" * 9]
)
def test_load_wants_a_plain_number(tmp_path: Path, value: str) -> None:
    """Anything else could mean a different number to the compiler."""
    with pytest.raises(HarnessError, match="plain number from 1 to 1024"):
        load(save(tmp_path, GOOD.replace("BYTES 2", f"BYTES {value}")))


def test_load_wants_one_number(tmp_path: Path) -> None:
    """With two values, we can't know which one the compiler uses."""
    with pytest.raises(HarnessError, match="more than one value: 2, 4"):
        load(save(tmp_path, GOOD + "#define LM_OBS_BYTES 4\n"))


def test_load_unreadable(tmp_path: Path) -> None:
    """A missing file gives a clear error."""
    with pytest.raises(HarnessError, match=r"none\.c can't be read"):
        load(tmp_path / "none.c")


@pytest.mark.parametrize("name", ['a"b.c', "a\nb.c", "a??b.c"])
def test_load_bad_name(name: str) -> None:
    """C can't include a file with such a name."""
    with pytest.raises(HarnessError, match="Rename it"):
        load(Path(name))


def test_build(tmp_path: Path) -> None:
    """Each program includes the harness and has the parts its job needs."""
    path = save(tmp_path / "user", GOOD)
    out = tmp_path / "out"
    out.mkdir()
    programs = build(load(path), out)
    texts = {p.name: p.read_text(encoding="utf-8") for p in out.iterdir()}
    assert sorted(texts) == [
        "lm_count.c",
        "lm_driver.c",
        "lm_safety.c",
        "lm_same_output.c",
        "lm_test.c",
    ]
    # The driver is compiled on its own, so no name in the harness can clash with it.
    assert '#include "' not in texts.pop(programs.driver.name)
    for text in texts.values():
        assert f'#include "{path.as_posix()}"\n#if LM_OBS_BYTES != 2\n#error ' in text
    safety = texts[programs.safety.name]
    assert safety.startswith("#define __CPROVER_assume(...)")
    for name in ("exit", "_Exit", "abort", "pthread_exit", "thrd_exit"):
        assert f"\nvoid {name}(" in safety
    runs = texts[programs.same_output.name].split("__CPROVER_initialize();")
    assert ["lm_observe(" in run for run in runs] == [True, True]
    for i in range(2):
        assert f"lm_a[{i}] == lm_b[{i}]" in texts[programs.same_output.name]
        assert f"__CPROVER_assume(lm_o{i} == lm_out[{i}]);" in texts[programs.count.name]
    assert "lm_o2" not in texts[programs.count.name]
    assert "CPROVER" not in texts[programs.test.name]


def test_build_never_changes_a_file(tmp_path: Path) -> None:
    """The harness stays the same, and an existing file is not replaced."""
    path = save(tmp_path, GOOD)
    mine = save(tmp_path, "mine", "lm_safety.c")
    with pytest.raises(FileExistsError):
        build(load(path), tmp_path)
    assert path.read_text(encoding="utf-8") == GOOD
    assert mine.read_text(encoding="utf-8") == "mine"


def test_build_bad_folder(tmp_path: Path) -> None:
    """CBMC crashes if its own program is in such a folder."""
    with pytest.raises(HarnessError, match="can't hold C programs"):
        build(load(save(tmp_path, GOOD)), tmp_path / "a??b")


@pytest.mark.skipif(sys.platform == "win32", reason="Windows does not allow these names")
@pytest.mark.parametrize("name", ['a "b"', "a\nb", "a??/b"])
def test_build_goes_through_a_link(tmp_path: Path, name: str) -> None:
    """A folder that C can't name is reached through a link."""
    path = save(tmp_path / name, GOOD)
    out = tmp_path / "out"
    out.mkdir()
    text = build(load(path), out).count.read_text(encoding="utf-8")
    assert text.startswith('#include "lm_harness/login.c"\n')
    assert (out / "lm_harness" / "login.c").samefile(path)
