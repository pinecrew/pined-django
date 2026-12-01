"""
`makemessages` — the table, and Django's command where there is none.

Against real gettext, in a project made up in a temporary directory.
"""

import io
import pathlib
import shutil
import textwrap
from collections.abc import Iterator

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.management.commands import makemessages as stock
from django.test import override_settings

from pined.django.commands.management.commands import makemessages
from pined.django.commands.management.commands.makemessages import Command
from tests.catalogs import write

VIEWS = """\
from django.utils.translation import gettext as _, ngettext

_("Hello")
ngettext("%(count)s apple", "%(count)s apples", 2)
"""

RU = pathlib.Path("locale/ru/LC_MESSAGES/django.po")

POT = pathlib.Path("locale/django.pot")


@pytest.fixture(autouse=True)
def project(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[pathlib.Path]:
    """
    A project directory, made the current one, with `locale` in `LOCALE_PATHS`.

    Yields:
        The directory.
    """

    monkeypatch.chdir(tmp_path)
    with override_settings(LOCALE_PATHS=[str(tmp_path / "locale")]):
        yield tmp_path


def table(text: str) -> None:
    """
    Put `[tool.pined-django.makemessages]` into the project's `pyproject.toml`.

    Args:
        text: The body of the table.
    """

    write("pyproject.toml", "[tool.pined-django.makemessages]\n" + textwrap.dedent(text))


def run(*arguments: str, command: str | stock.Command = "makemessages") -> str:
    """
    Run the command and hand back what it wrote.
    """

    out = io.StringIO()
    call_command(command, *arguments, stdout=out)
    return out.getvalue()


def references(text: str) -> list[str]:
    """
    The `#:` lines of a catalog.
    """

    return [line for line in text.splitlines() if line.startswith("#:")]


def snapshot(root: pathlib.Path) -> dict[str, str]:
    """
    Every file under a directory, without the line that changes every minute.

    Returns:
        The text of each, by its path from `root`.
    """

    return {
        path.relative_to(root).as_posix(): "".join(
            line
            for line in path.read_text(encoding="utf-8").splitlines(keepends=True)
            if not line.startswith('"POT-Creation-Date:')
        )
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_without_a_table_it_is_stock_django(project: pathlib.Path) -> None:
    """
    The same catalogs and the same output as Django's own command, from a
    catalog Django made; the template kept differs by its `fuzzy` flag.
    """

    write("app/views.py", VIEWS + '_("Gone")\n')
    write("app/templates/page.html", '{% load i18n %}{% translate "Page" %}\n')
    run("-l", "ru", command=stock.Command())
    write("app/views.py", VIEWS)

    outputs = {}
    for name in ("stock", "ours"):
        shutil.copytree(project / "app", project / name / "app")
        shutil.copytree(project / "locale", project / name / "locale")
        with (
            pytest.MonkeyPatch.context() as monkeypatch,
            override_settings(LOCALE_PATHS=[str(project / name / "locale")]),
        ):
            monkeypatch.chdir(project / name)
            command = stock.Command() if name == "stock" else "makemessages"
            outputs[name] = run("-l", "ru", "--keep-pot", "--no-obsolete", command=command)

    stock_files = snapshot(project / "stock")
    stock_files["locale/django.pot"] = stock_files["locale/django.pot"].replace("#, fuzzy\n", "", 1)
    assert outputs["ours"] == outputs["stock"]
    assert snapshot(project / "ours") == stock_files


def test_a_new_catalog_is_django_s_without_fuzzy(project: pathlib.Path) -> None:
    """
    The copy of the template Django makes, `Plural-Forms` of the locale
    included, but for the `fuzzy` flag on its header, which `msgattrib
    --clear-fuzzy --empty` would wipe out whole.
    """

    write("app/views.py", VIEWS)
    catalogs = {}
    for name, command in (("stock", stock.Command()), ("ours", "makemessages")):
        shutil.rmtree(project / "locale", ignore_errors=True)
        (project / "locale").mkdir()
        run("-l", "ru", command=command)
        catalogs[name] = snapshot(project / "locale")["ru/LC_MESSAGES/django.po"]

    assert catalogs["ours"] == catalogs["stock"].replace("#, fuzzy\n", "", 1)


def test_a_table() -> None:
    """
    Tool options on the instance, the class keeping Django's and the command
    line going on top; extensions of the domain unless `-e` names others;
    clutter gone from the catalog written.
    """

    table(
        """\
        msgattrib-options = ["--no-obsolete", "--sort-output"]
        clean = true
        extend-clutter = ["Last-Translator"]
        domains.django.extensions = ["jinja"]
        """
    )
    write("app/views.py", '_("Hello")\n')
    write("app/page.jinja", '{% translate "Jinja" %}\n')
    command = Command()

    run("-l", "ru", "--keep-pot", "--no-location", command=command)

    assert command.msgattrib_options == ["--no-obsolete", "--sort-output", "--no-location"]
    assert Command.msgattrib_options == stock.Command.msgattrib_options == ["--no-obsolete"]
    assert [line for line in POT.read_text(encoding="utf-8").splitlines() if line.startswith("msgid ")] == [
        'msgid ""',
        'msgid "Jinja"',
    ]
    catalog = RU.read_text(encoding="utf-8")
    for header in ("POT-Creation-Date", "Report-Msgid-Bugs-To", "Last-Translator"):
        assert f'"{header}:' not in catalog

    run("-l", "ru", "--keep-pot", "-e", "py")

    assert 'msgid "Hello"' in POT.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("table_text", "arguments", "dropped"),
    [
        ("", [], False),
        ("no-obsolete = true\n", [], True),
        ('msgattrib-options = ["--no-obsolete", "--sort-output"]\n', [], True),
        ('msgattrib-options = ["--no-obsolete", "--sort-output"]\nno-obsolete = false\n', [], False),
        ("no-obsolete = false\n", ["--no-obsolete"], True),
    ],
    ids=["stock", "on", "implied-by-msgattrib-options", "written-wins", "command-line-wins"],
)
def test_no_obsolete(table_text: str, arguments: list[str], dropped: bool) -> None:
    """
    A translated message gone from the code stays in the catalog as obsolete,
    unless `msgattrib` runs: asked for outright, implied by `msgattrib-options`,
    which Django runs only under `--no-obsolete`, or on the command line,
    which the table cannot turn off.
    """

    table(table_text)
    write("app/views.py", VIEWS + '_("Gone")\n')
    run("-l", "ru")
    # `msgmerge` keeps only a translated message as obsolete.
    write(RU, RU.read_text(encoding="utf-8").replace('msgid "Gone"\nmsgstr ""', 'msgid "Gone"\nmsgstr "Ушло"'))
    write("app/views.py", VIEWS)

    run("-l", "ru", *arguments)

    assert ('#~ msgid "Gone"' in RU.read_text(encoding="utf-8")) is not dropped


ALL = ["#: mst/views.py:2", "#: tms/templates/page.html:2", "#: tms/views.py:1"]
"""
The references of every file but `app/views.py`, in the order Django sorts them.
"""


@pytest.mark.parametrize(
    ("roots", "expected"),
    [
        ('domains.django.roots = ["tms", "mst", "tms/templates"]', ALL),
        ('domains.django.roots = ["."]', ["#: app/views.py:1", *ALL]),
        ('domains.djangojs.roots = ["frontend"]', ["#: app/views.py:1", *ALL]),
    ],
    ids=["each-file-once", "current-directory", "another-domain"],
)
def test_roots(roots: str, expected: list[str]) -> None:
    """
    Only the configured roots are walked, each file once, under its own name
    — Django cuts two characters off a path, expecting `./`; `.` is walked as
    Django walks it, and `roots` of `djangojs` leave `django` walking the
    current directory.
    """

    table(roots + "\n")
    write("app/views.py", '_("App")\n')
    write("tms/views.py", '_("Tms")\n')
    write("tms/templates/page.html", '{% load i18n %}\n{% translate "Page" %}\n')
    write("mst/views.py", '\n_("Mst")\n')

    run("-l", "ru", "--keep-pot")

    assert references(POT.read_text(encoding="utf-8")) == expected


@pytest.mark.parametrize(
    ("table_text", "message"),
    [
        ('domains.django.roots = ["../elsewhere"]', "is not under the current directory"),
        ('domains.django.roots = ["msts"]', "domains.django.roots: msts is not a directory"),
        ('domains.django.roots = ["mst/views.py"]', "domains.django.roots: mst/views.py is not a directory"),
        ('clean = "yes"', r"pyproject\.toml: tool\.pined-django\.makemessages\.clean: "),
    ],
    ids=["outside", "typo", "file", "bad-table"],
)
def test_a_wrong_table(table_text: str, message: str) -> None:
    """
    A `CommandError` before anything is written: a root Django would walk
    nothing under would have `no-obsolete` drop the translations of what it
    holds.
    """

    table(table_text + "\n")
    write("mst/views.py", '_("Mst")\n')

    with pytest.raises(CommandError, match=message):
        run("-l", "ru")

    assert not RU.exists()


def test_locale_paths_first(project: pathlib.Path) -> None:
    """
    A file goes to the first `LOCALE_PATHS` entry whose parent holds it.

    Not to `mst/audit/locale`, which Django finds on the way down, and not to
    `mst/locale` for `mstx`, whose path only starts with `mst`.
    """

    table("locale-paths-first = true\n")
    write("mst/audit/views.py", '_("Audit")\n')
    (project / "mst/audit/locale").mkdir()
    write("mstx/views.py", '_("Mstx")\n')
    write("tms/views.py", '_("Tms")\n')
    (project / "locale").mkdir()

    with override_settings(LOCALE_PATHS=[str(project / "mst/locale"), str(project / "locale")]):
        run("-l", "ru", "--keep-pot")

    assert references(pathlib.Path("mst/locale/django.pot").read_text(encoding="utf-8")) == ["#: mst/audit/views.py:1"]
    assert references(POT.read_text(encoding="utf-8")) == ["#: mstx/views.py:1", "#: tms/views.py:1"]
    assert not (project / "mst/audit/locale/django.pot").exists()


def test_windows_references(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Backslashes and the `.\\` in front go from the template's references.
    """

    template = '#: .\\app\\views.py:1 .\\app\\templates\\page.html:2\r\nmsgid "Hello"\r\nmsgstr ""\r\n'
    potfile = write(POT, template)
    monkeypatch.setattr(makemessages, "WINDOWS", True)
    monkeypatch.setattr(stock.Command, "build_potfiles", lambda _: [str(potfile)])

    assert Command().build_potfiles() == [str(potfile)]

    expected = '#: app/views.py:1 app/templates/page.html:2\r\nmsgid "Hello"\r\nmsgstr ""\r\n'
    assert potfile.read_bytes().decode() == expected
