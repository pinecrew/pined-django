"""
`po` — catalog text, taken apart and put back together.
"""

import os
import pathlib
import textwrap

import pytest

from pined.django.commands.config import CLUTTER
from pined.django.commands.po import (
    Header,
    clean,
    normalize_locations,
    rewrite,
    split_header,
    unfuzzy,
)
from tests.catalogs import load

MESSAGES = load("messages")
"""
A plural message and a wrapped one, after the blank line that ends a header.
"""

CATALOG = load("header") + MESSAGES
"""
A whole catalog: comments, a fuzzy metadata entry with a wrapped header and
the clutter, then `MESSAGES`.
"""


def catalog(headers: str, messages: str = MESSAGES) -> str:
    """
    A catalog with the given header lines and the shared messages.

    Args:
        headers: The lines after `msgstr ""`, dedented.
        messages: What follows them, from the blank line on.

    Returns:
        The catalog.
    """

    return 'msgid ""\nmsgstr ""\n' + textwrap.dedent(headers) + messages


def test_the_header_is_split_out() -> None:
    """
    A wrapped header stays one, with every line of it.
    """

    split = split_header(CATALOG)

    assert split is not None
    preamble, headers, rest = split
    assert preamble.endswith('#, fuzzy\nmsgid ""\nmsgstr ""\n')
    assert [header.name for header in headers][3:5] == ["Language-Team", "Language"]
    assert headers[3].text == '"Language-Team: Alice <alice@example.com>, Bob "\n"<bob@example.com>\\n"\n'
    assert rest == MESSAGES
    assert preamble + "".join(header.text for header in headers) + rest == CATALOG


def test_a_header_written_on_the_msgstr_line_is_split_out() -> None:
    """
    gettext writes a lone header on the `msgstr` line itself.
    """

    split = split_header('msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\r\n\r\nmsgid "a"\r\n')

    assert split == (
        'msgid ""\nmsgstr ""\r\n',
        [Header('"Content-Type: text/plain; charset=UTF-8\\n"\r\n')],
        '\r\nmsgid "a"\r\n',
    )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "# only a comment\n",
        'msgid "a"\nmsgstr "b"\n',
        'msgid ""\n"wrapped"\nmsgstr "b"\n',
        'msgctxt "menu"\nmsgid ""\nmsgstr ""\n',
    ],
    ids=["empty", "comments", "message", "wrapped-msgid", "msgctxt"],
)
def test_no_metadata_entry(text: str) -> None:
    """
    An empty `msgid` is a metadata entry only as a whole `msgid ""` line,
    followed by a `msgstr`, and with no context.
    """

    assert split_header(text) is None


def test_a_header_with_an_escaped_backslash_before_n_goes_on() -> None:
    r"""
    `\\n"` ends a backslash, not the header.
    """

    headers = Header.parse(['"X-Path: C:\\\\n"\n', '"ew\\n"\n', '"Language: ru"\n'])

    assert [header.name for header in headers] == ["X-Path", "Language"]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            CATALOG,
            CATALOG.replace('"Report-Msgid-Bugs-To: \\n"\n', "")
            .replace('"POT-Creation-Date: 2026-12-01 12:00+0000\\n"\n', "")
            .replace('"X-Generator: Poedit 3.4\\n"\n', ""),
        ),
        (
            catalog('"POT-Creation-Date: 2026-12-01 12:00+0000\\n"\n"X-Generator: Poedit 3.4\\n"\n'),
            'msgid ""\nmsgstr ""\n' + MESSAGES,
        ),
    ],
    ids=["wrapped-neighbour", "every-header"],
)
def test_clean(text: str, expected: str) -> None:
    """
    Every clutter header goes, the rest stays byte for byte; with all of them
    gone, an empty `msgstr ""` is left, still a valid metadata entry.
    """

    assert clean(text, CLUTTER) == expected
    assert clean(text.replace("\n", "\r\n"), CLUTTER) == expected.replace("\n", "\r\n")


@pytest.mark.parametrize(
    ("text", "clutter"),
    [
        ('msgid ""\nmsgstr "Content-Type: text/plain; charset=UTF-8\\n"\n\nmsgid "a"\nmsgstr "b"\n', CLUTTER),
        (CATALOG, ()),
        (MESSAGES, CLUTTER),
    ],
    ids=["one-line-msgstr", "no-clutter", "no-metadata-entry"],
)
def test_clean_with_nothing_to_drop(text: str, clutter: tuple[str, ...]) -> None:
    """
    Nothing to drop is nothing written: the text itself comes back.
    """

    assert clean(text, clutter) is text


def test_unfuzzy() -> None:
    """
    Only the flag of the metadata entry goes, and only `fuzzy` of its flags;
    a fuzzy message stays fuzzy.
    """

    text = '# Russian.\n#, fuzzy, no-wrap\nmsgid ""\nmsgstr ""\n"Language: ru\\n"\n\n#, fuzzy\nmsgid "a"\nmsgstr "б"\n'

    assert unfuzzy(text) == text.replace("#, fuzzy, no-wrap\n", "#, no-wrap\n", 1)
    assert unfuzzy(text.replace(", no-wrap", "")) == text.replace("#, fuzzy, no-wrap\n", "", 1)
    assert unfuzzy(MESSAGES) is MESSAGES


def test_normalize_locations() -> None:
    """
    Only `#:` lines change, and every path on them.
    """

    text = '#: .\\app\\views.py:12 .\\app\\templates\\page.html:3\r\n#. .\\kept\\as\\is\r\nmsgid "a\\\\b"\r\n'

    assert normalize_locations(text) == (
        '#: app/views.py:12 app/templates/page.html:3\r\n#. .\\kept\\as\\is\r\nmsgid "a\\\\b"\r\n'
    )


def test_rewrite_writes_only_a_change(tmp_path: pathlib.Path) -> None:
    """
    An unchanged catalog is not touched; a changed one keeps its endings.
    """

    path = tmp_path / "django.po"
    path.write_bytes(CATALOG.replace("\n", "\r\n").encode())
    os.utime(path, (0, 0))

    rewrite(path, lambda text: text)

    assert path.stat().st_mtime == 0

    rewrite(path, lambda text: clean(text, CLUTTER))

    assert path.read_bytes() == clean(CATALOG, CLUTTER).replace("\n", "\r\n").encode()
