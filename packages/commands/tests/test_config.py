"""
`config` — the `[tool.pined-django.makemessages]` table, found and parsed.
"""

import pathlib
import re
import textwrap

import pytest

from pined.django.commands.config import (
    CLUTTER,
    ConfigError,
    DomainConfig,
    FailOnKind,
    MakemessagesConfig,
    load_config,
)

HEADER = "[tool.pined-django.makemessages]\n"


def write(directory: pathlib.Path, text: str) -> pathlib.Path:
    """
    Put a `pyproject.toml` into `directory`.

    Args:
        directory: Where it goes; made if missing.
        text: Its contents, dedented.

    Returns:
        The file.
    """

    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "pyproject.toml"
    path.write_text(textwrap.dedent(text), encoding="utf-8")
    return path


def test_the_lookup(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Up from a relative start, past a file without the table, to the nearest
    one with it.

    `manage.py` sits at the root and a command can run from under it; the
    root of a uv workspace does not hide the table of a project under it.
    """

    write(tmp_path, HEADER)
    path = write(tmp_path / "web", HEADER)
    write(tmp_path / "web" / "app", "[tool.pined-django]\nother = 1\n")
    (tmp_path / "web" / "app" / "templates").mkdir()
    monkeypatch.chdir(tmp_path / "web" / "app" / "templates")

    _, base = load_config(pathlib.Path())

    assert base == path.parent.resolve()


@pytest.mark.parametrize("text", ["[project]\nname = 'web'\n", HEADER])
def test_stock_django(tmp_path: pathlib.Path, text: str) -> None:
    """
    No table, or an empty one, changes nothing.
    """

    write(tmp_path, text)

    config, _ = load_config(tmp_path)

    assert config == MakemessagesConfig()


def test_a_table(tmp_path: pathlib.Path) -> None:
    """
    Every key lands in its field as written: options in order, extensions
    without the dot Django adds, paths unresolved.
    """

    write(
        tmp_path,
        HEADER
        + f"""
        xgettext-options = ["--from-code=UTF-8", "--add-comments=Translators"]
        msguniq-options = []
        no-obsolete = true
        locale-paths-first = true
        clean = true
        clutter = ["X-Generator"]
        extend-clutter = ["Last-Translator"]
        catalogs = ["locale", '{tmp_path / "elsewhere"}']
        fail-on."*" = ["fuzzy", "untranslated"]
        fail-on.ru_RU = []
        domains.django.extensions = ["html", ".txt"]
        domains.django.roots = ["mst"]
        domains.djangojs.roots = ["static"]
        """,
    )

    config, _ = load_config(tmp_path)

    assert config == MakemessagesConfig(
        xgettext_options=("--from-code=UTF-8", "--add-comments=Translators"),
        msguniq_options=(),
        no_obsolete=True,
        locale_paths_first=True,
        clean=True,
        clutter=("X-Generator",),
        extend_clutter=("Last-Translator",),
        catalogs=(pathlib.Path("locale"), tmp_path / "elsewhere"),
        fail_on={"*": (FailOnKind.FUZZY, FailOnKind.UNTRANSLATED), "ru_RU": ()},
        domains={
            "django": DomainConfig(extensions=("html", ".txt"), roots=(pathlib.Path("mst"),)),
            "djangojs": DomainConfig(roots=(pathlib.Path("static"),)),
        },
    )


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ({}, False),
        ({"no-obsolete": True}, True),
        ({"msgattrib-options": []}, True),
        ({"msgattrib-options": [], "no-obsolete": False}, False),
    ],
)
def test_no_obsolete(table: dict, expected: bool) -> None:
    """
    Off unless asked for, outright or through `msgattrib-options`, which runs
    only under `--no-obsolete`; set, it wins.
    """

    assert MakemessagesConfig.from_dict(table).get_no_obsolete() is expected


@pytest.mark.parametrize(
    ("table", "expected"),
    [
        ({}, CLUTTER),
        ({"clutter": ["X-Generator"]}, ("X-Generator",)),
        ({"extend-clutter": ["Last-Translator", "X-Generator"]}, ("Last-Translator", *CLUTTER)),
        (
            {"clutter": ["X-Generator", "POT-Creation-Date"], "extend-clutter": ["POT-Creation-Date", "Language"]},
            ("Language", "POT-Creation-Date", "X-Generator"),
        ),
    ],
)
def test_clutter(table: dict, expected: tuple[str, ...]) -> None:
    """
    `clutter` replaces the defaults, `extend-clutter` adds to them; the
    union is sorted, repeats dropped.
    """

    assert MakemessagesConfig.from_dict(table).get_clutter() == expected


@pytest.mark.parametrize(
    ("fail_on", "locale", "expected"),
    [
        ({}, "ru", tuple(FailOnKind)),
        ({"*": ("untranslated",)}, None, ("untranslated",)),
        ({"*": ("untranslated",), "ru": ()}, "ru", ()),
        ({"*": ("untranslated",), "ru": ("fuzzy",)}, "en", ("untranslated",)),
        ({"ru": ("fuzzy",)}, None, tuple(FailOnKind)),
    ],
)
def test_fail_on_for(fail_on: dict, locale: str | None, expected: tuple[str, ...]) -> None:
    """
    The locale's own entry, else `"*"`, else every finding.
    """

    assert MakemessagesConfig(fail_on=fail_on).fail_on_for(locale) == expected


@pytest.mark.parametrize(
    ("table", "key", "problem"),
    [
        ("unknown = 1", "unknown", "unknown key"),
        ("xgettext_options = []", "xgettext_options", "unknown key"),
        ("domains.django.root = []", "domains.django.root", "unknown key"),
        ("domains.django = 1", "domains.django", "must be a table"),
        ("fail-on = ['fuzzy']", "fail-on", "must be a table"),
        ("xgettext-options = '--no-wrap'", "xgettext-options", "must be an array of strings"),
        ("clean = 0", "clean", "must be true or false"),
        ('fail-on."*" = ["obsolete"]', "fail-on.*", "unknown finding 'obsolete'"),
    ],
)
def test_a_wrong_table(tmp_path: pathlib.Path, table: str, key: str, problem: str) -> None:
    """
    The first problem stops the run, naming the file and the key.
    """

    write(tmp_path, HEADER + table + "\n")

    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path)

    pyproject = tmp_path.resolve() / "pyproject.toml"
    assert str(caught.value).startswith(f"{pyproject}: tool.pined-django.makemessages.{key}: {problem}")


def test_a_table_that_is_not_a_table(tmp_path: pathlib.Path) -> None:
    """
    `makemessages = true` is the table's key with the wrong value.
    """

    write(tmp_path, "[tool.pined-django]\nmakemessages = true\n")

    with pytest.raises(ConfigError, match=r": tool\.pined-django\.makemessages: must be a table$"):
        load_config(tmp_path)


@pytest.mark.parametrize("text", [b"[tool.pined-django.makemessages\n", b"name = '\xff'\n"])
def test_a_file_that_is_not_toml(tmp_path: pathlib.Path, text: bytes) -> None:
    """
    Named even on the way up to the table: whether it has one cannot be told
    without parsing it.
    """

    write(tmp_path, HEADER)
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "pyproject.toml").write_bytes(text)

    with pytest.raises(ConfigError) as caught:
        load_config(tmp_path / "web")

    assert str(caught.value).startswith(f"{tmp_path.resolve() / 'web' / 'pyproject.toml'}: not valid TOML: ")


def test_the_readme_documents_every_key_there_is() -> None:
    """
    The README's table of keys is the table `config` reads, no more, no less.

    A row's key is its first code span: `domains.<domain>.roots` stands for
    `domains` and for `roots` inside it, `fail-on.<locale>` for `fail-on`.
    """

    readme = (pathlib.Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    sections = re.split(r"^#{2,4} ", readme, flags=re.MULTILINE)
    section = next(each for each in sections if each.startswith("`[tool.pined-django.makemessages]`\n"))
    documented = {row[1] for row in re.finditer(r"^\| `([^`]+)`", section, flags=re.MULTILINE)}

    assert {key.split(".", 1)[0] for key in documented} == set(MakemessagesConfig.keys())
    assert {key.rsplit(".", 1)[1] for key in documented if key.startswith("domains.")} == set(DomainConfig.keys())
