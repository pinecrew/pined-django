"""
`translate_check` — findings, repairs, the report and its exit code.

Against real gettext: what it says about a catalog is the point.
"""

import io
import pathlib
import subprocess
import sys

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from pined.django.commands.config import CLUTTER, TABLE, FailOnKind
from pined.django.commands.translate_check import check_file, main, run
from tests.catalogs import load, write

CLEAN = load("clean")
"""
A Russian catalog with nothing to report.
"""

CLUTTERED = load("cluttered")
"""
`CLEAN` with two clutter headers among the others.
"""

HEADLESS = load("headless")
"""
The messages of `CLEAN` without a metadata entry.
"""

UNFINISHED = load("unfinished")
"""
A catalog with one or more of every finding for a translator.
"""

LINES = UNFINISHED.splitlines()

RU = pathlib.Path("locale/ru/LC_MESSAGES/django.po")


@pytest.fixture(autouse=True)
def project(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> pathlib.Path:
    """
    An empty project directory, made the current one for every test.

    Returns:
        The directory.
    """

    monkeypatch.chdir(tmp_path)
    return tmp_path


def check(*roots: str | pathlib.Path, fix: bool = False, verbose: bool = False) -> tuple[int, str, str]:
    """
    Run the check over the roots and hand back what it said.

    Returns:
        The exit code, stdout and stderr.
    """

    out, err = io.StringIO(), io.StringIO()
    code = run([pathlib.Path(root) for root in roots], fix=fix, verbose=verbose, stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def table(directory: pathlib.Path, text: str) -> pathlib.Path:
    """
    Put `[tool.pined-django.makemessages]` into the `pyproject.toml` there.

    Returns:
        The file.
    """

    return write(directory / "pyproject.toml", f"[{TABLE}]\n{text}")


def test_clutter() -> None:
    """
    Named in the order of `get_clutter`, not of the file, and left in place;
    `--fix` drops it and keeps the rest byte for byte, line endings included.
    """

    write(RU, CLUTTERED.replace("\n", "\r\n"))
    line = f"{RU}: clutter (POT-Creation-Date, X-Generator)\n"

    assert check() == (1, line, "")
    assert RU.read_bytes().decode() == CLUTTERED.replace("\n", "\r\n")
    assert check(fix=True) == (0, line, "")
    assert RU.read_bytes().decode() == CLEAN.replace("\n", "\r\n")


def test_findings_for_a_translator() -> None:
    """
    Counted in the order of `FailOnKind`, and with `-v` located in file
    order, at the first line of the entry. A fuzzy message is only fuzzy,
    empty or not; a plural one has as many forms as `Plural-Forms` says, or
    as its highest index without it.
    """

    write(RU, UNFINISHED)
    locations = [
        f"  {RU}:{LINES.index(first) + 1}: {kind}\n"
        for first, kind in (
            ('msgid "untranslated"', "untranslated"),
            ('msgid "also untranslated"', "untranslated"),
            ("#, fuzzy", "fuzzy"),
            ('msgid "%(count)s order"', "partial-plural"),
        )
    ]

    assert check(verbose=True) == (1, f"{RU}: untranslated: 2, partial-plural: 1, fuzzy: 1\n" + "".join(locations), "")

    header = 'msgid ""\nmsgstr ""\n"Content-Type: text/plain; charset=UTF-8\\n"\n\n'
    write(RU, header + 'msgid "a"\nmsgid_plural "as"\nmsgstr[0] "x"\nmsgstr[2] "x"\n\n#, fuzzy\nmsgid "b"\nmsgstr ""\n')

    assert check() == (1, f"{RU}: partial-plural: 1, fuzzy: 1\n", "")


def test_fail_on(project: pathlib.Path) -> None:
    """
    It decides about the findings for a translator alone, which are still
    reported; clutter and a broken header fail whatever it says. A locale it
    names without a catalog is likely a typo, and worth a warning.
    """

    write(RU, CLEAN + '\nmsgid "untranslated"\nmsgstr ""\n')
    pyproject = table(project, 'fail-on."*" = ["fuzzy"]\nfail-on.pt_br = []\n')
    warning = f"warning: {pyproject}: tool.pined-django.makemessages.fail-on.pt_br: no catalog of this locale\n"

    assert check() == (0, f"{RU}: untranslated: 1\n", warning)

    table(project, 'fail-on."*" = []\n')
    for text, line in ((CLUTTERED, "clutter (POT-Creation-Date, X-Generator)"), (HEADLESS, "header broken")):
        write(RU, text)

        assert check(fix=text is HEADLESS) == (1, f"{RU}: {line}\n", "")


def test_roots(project: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Other people's catalogs, under `.venv`, `.git` and `node_modules`, are
    not looked into; without roots `catalogs` decides, from the directory of
    `pyproject.toml`; a root or an entry that is not there exits with 2
    rather than pass for a clean tree.
    """

    for path in (RU, "locale/.venv/django.po", "locale/.git/django.po", "locale/x/node_modules/django.po", "other.po"):
        write(path, CLUTTERED)
    (project / "sub").mkdir()
    monkeypatch.chdir(project / "sub")
    pyproject = table(project, 'catalogs = ["locale"]\n')
    line = f"{project / RU}: clutter (POT-Creation-Date, X-Generator)\n"

    typo = f"{project / 'lcoale'} is neither a directory nor a .po file"

    assert check() == (1, line, "")
    assert check(project / "other.po") == (1, line.replace(str(project / RU), str(project / "other.po")), "")
    assert check("lcoale") == (2, "", "lcoale is neither a directory nor a .po file\n")
    table(project, 'catalogs = ["lcoale"]\n')
    assert check() == (2, "", f"{pyproject}: {TABLE}.catalogs: {typo}\n")


PLURALS = load("plurals")
"""
Plural messages in every shape a form can be left untranslated in.
"""


def test_plural_forms() -> None:
    """
    Every form counts, wrapped strings joined, an entry not separated by a
    blank line still its own; obsolete messages left out.
    """

    path = write(RU, PLURALS)

    assert check_file(path, CLUTTER).findings == {
        FailOnKind.UNTRANSLATED: [46],
        FailOnKind.PARTIAL_PLURAL: [13, 19, 24, 48],
        FailOnKind.FUZZY: [33],
    }


HEADER = 'msgid ""\nmsgstr ""\n'


@pytest.mark.parametrize(
    ("text", "broken"),
    [
        (CLEAN, False),
        (HEADLESS, True),
        (HEADER + '"Content-Type: text/plain\\n"\n"Language: ru\\n"\n', True),
        (HEADER, True),
        ('msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n', False),
    ],
    ids=["whole", "no-entry", "no-charset", "no-headers", "one-line"],
)
def test_header_broken(text: str, broken: bool) -> None:
    """
    Without a `charset=`, gettext reads the catalog as ASCII.
    """

    assert check_file(write(RU, text), CLUTTER).header_broken is broken


def test_main(project: pathlib.Path, capsys: pytest.CaptureFixture[str]) -> None:
    """
    The script reads the table from the current directory up, and takes
    `-v` and roots; a table it cannot read exits with 2.
    """

    (project / "pyproject.toml").write_text(
        '[tool.pined-django.makemessages]\ncatalogs = ["locale"]\nfail-on."*" = ["fuzzy"]\n', encoding="utf-8"
    )
    write(RU, CLEAN + '\nmsgid "untranslated"\nmsgstr ""\n')
    write(pathlib.Path("other/django.po"), CLUTTERED)

    assert main(["-v", "locale"]) == 0
    assert capsys.readouterr().out.startswith(f"locale/ru/LC_MESSAGES/django.po: untranslated: 1\n  {RU}:")

    (project / "pyproject.toml").write_text("[tool.pined-django.makemessages]\nclean = 1\n", encoding="utf-8")

    assert main([]) == 2
    assert capsys.readouterr().err.endswith("clean: must be true or false\n")


def test_the_command(project: pathlib.Path) -> None:
    """
    Writes what the script does, and nothing for a clean catalog, since
    `OutputWrapper` turns an empty write into an empty line; exits with the
    script's code, and a table it cannot read is a `CommandError` with 2.
    """

    write(RU, CLUTTERED)
    write(pathlib.Path("locale/de/LC_MESSAGES/django.po"), CLEAN.replace('"Language: ru', '"Language: de'))
    out = io.StringIO()

    call_command("translate_check", "--fix", stdout=out)

    assert out.getvalue() == f"{RU}: clutter (POT-Creation-Date, X-Generator)\n"

    write(RU, UNFINISHED)

    with pytest.raises(SystemExit) as raised:
        call_command("translate_check", stdout=io.StringIO())

    assert raised.value.code == 1

    (project / "pyproject.toml").write_text("[tool.pined-django.makemessages]\nclean = 1\n", encoding="utf-8")

    with pytest.raises(CommandError, match=r"clean: must be true or false$") as error:
        call_command("translate_check")

    assert error.value.returncode == 2


def test_the_module_does_without_django() -> None:
    """
    The script runs where no settings module is, and so must not import
    Django, not even through a sibling module.
    """

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "import sys, pined.django.commands.translate_check; sys.exit('django' in sys.modules)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 0, result.stderr
