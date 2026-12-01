"""
A gettext catalog: its text, taken apart and put back together.

Shared by `makemessages` and `translate_check`, and so free of Django; no
gettext tool is run here either. Only what must keep the rest of the file
byte for byte is here: reading the messages is `polib`'s.
"""

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Self

LINE = re.compile(r"[^\n]*\n|[^\n]+")
"""
A line with its ending, `\\r\\n` included; only `\\n` breaks a line, as in
gettext.
"""


@dataclass(frozen=True, slots=True)
class Header:
    r"""
    A header of the metadata entry, together with the lines it wraps onto.

    A catalog opens with a metadata entry: comments, `msgid ""`, `msgstr ""`
    and then the headers, one `"Name: value\n"` string per line, up to the
    first blank line. A long header is wrapped over several such strings, and
    only the last of them carries the escaped newline:

        "Language-Team: Alice <alice@example.com>, Bob "
        "<bob@example.com>\n"

    `text` holds those lines verbatim, line endings included, so a header that
    survives is written back byte for byte.
    """

    END: ClassVar[re.Pattern[str]] = re.compile(r'(?<!\\)(?:\\\\)*\\n"\s*$')
    """
    The escaped newline a header ends with, however many lines it spans; an
    escaped backslash before an `n` is not one.
    """

    text: str
    """
    The lines the header takes in the file, verbatim.
    """

    @classmethod
    def parse(cls, lines: Sequence[str]) -> list[Self]:
        """
        Split the header lines of a metadata entry into headers.

        Only the last line of a header ends with `END`, so cutting after it
        keeps wrapped lines with the header they belong to. A last header
        without the escaped newline still is one.

        Args:
            lines: The string lines after `msgstr ""`, with their endings.

        Returns:
            The headers, in file order.
        """

        headers: list[Self] = []
        chunk: list[str] = []
        for line in lines:
            chunk.append(line)
            if cls.END.search(line):
                headers.append(cls("".join(chunk)))
                chunk = []
        if chunk:
            headers.append(cls("".join(chunk)))
        return headers

    @property
    def name(self) -> str:
        r"""
        The name the header declares.

        `X-Generator` for `"X-Generator: Poedit 3.4\n"`.
        """

        name, _, _ = self.text.removeprefix('"').partition(":")
        return name


def ending(line: str) -> str:
    """
    The line ending a line carries.

    Args:
        line: The line.

    Returns:
        `\\n`, `\\r\\n` or nothing, for the last line of a file.
    """

    return line[len(line.rstrip("\r\n")) :]


def split_header(text: str) -> tuple[str, list[Header], str] | None:
    """
    Take a catalog apart around the headers of its metadata entry.

    The metadata entry is the first one, with an empty `msgid`. gettext writes
    a single header on the `msgstr` line itself; that `msgstr` comes back as
    `msgstr ""` and its string as the first header, so only there do the
    three parts joined differ from `text`.

    Args:
        text: The catalog.

    Returns:
        Everything up to the headers (comments, `msgid ""`, `msgstr ""`), the
        headers, and the rest of the file from the line after them; `None`
        when the first entry is not a metadata entry.
    """

    lines = LINE.findall(text)
    index = 0
    while index < len(lines) and (lines[index].startswith("#") or not lines[index].strip()):
        index += 1
    if index + 1 >= len(lines) or lines[index].rstrip() != 'msgid ""' or not lines[index + 1].startswith("msgstr "):
        return None
    msgstr = lines[index + 1]
    end = index + 2
    while end < len(lines) and lines[end].startswith('"'):
        end += 1
    block = lines[index + 2 : end]
    if msgstr.rstrip() != 'msgstr ""':
        block.insert(0, msgstr.removeprefix("msgstr ").lstrip(" "))
        msgstr = 'msgstr ""' + ending(msgstr)
    return "".join(lines[: index + 1]) + msgstr, Header.parse(block), "".join(lines[end:])


def clean(text: str, clutter: Sequence[str]) -> str:
    """
    Drop the noisy headers from the metadata entry, leaving the rest untouched.

    Args:
        text: The catalog.
        clutter: Names of the headers to drop.

    Returns:
        The catalog without them; `text` itself when there was none.
    """

    split = split_header(text)
    if split is None:
        return text
    preamble, headers, rest = split
    kept = [header for header in headers if header.name not in clutter]
    if len(kept) == len(headers):
        return text
    return preamble + "".join(header.text for header in kept) + rest


def unfuzzy(text: str) -> str:
    """
    Take the `fuzzy` flag off the metadata entry.

    A template's entry carries it, and so does the copy of it Django makes a
    new catalog of: `msgattrib --clear-fuzzy --empty` then wipes the entry
    out whole, and with it the `charset` gettext needs. Taken off the
    template, it is off the copy too.

    Args:
        text: The catalog.

    Returns:
        The catalog with the flag off its metadata entry; the messages stay
        as they are.
    """

    split = split_header(text)
    if split is None:
        return text
    preamble, headers, rest = split
    lines = []
    for line in LINE.findall(preamble):
        if line.startswith("#,"):
            flags = [flag.strip() for flag in line[2:].split(",")]
            kept = [flag for flag in flags if flag != "fuzzy"]
            if len(kept) != len(flags):
                line = "#, " + ", ".join(kept) + ending(line) if kept else ""  # noqa: PLW2901
        lines.append(line)
    return "".join(lines) + "".join(header.text for header in headers) + rest


def normalize_locations(text: str) -> str:
    """
    Write the `#:` references of a catalog made on Windows as on POSIX.

    `.\\app\\views.py:12` becomes `app/views.py:12`; every other line is
    left as it is.

    Args:
        text: The catalog.

    Returns:
        The catalog with forward slashes in its references.
    """

    return "".join(
        "#: " + " ".join(path.removeprefix(".\\").replace("\\", "/") for path in line[3:].split(" "))
        if line.startswith("#: ")
        else line
        for line in LINE.findall(text)
    )


def rewrite(path: Path, change: Callable[[str], str]) -> None:
    """
    Pass a catalog through a function, writing it back only when it changed.

    In UTF-8 with `newline=""`: every line keeps its own ending, and a catalog
    rewritten without a change in meaning stays byte for byte.

    Args:
        path: The catalog or template.
        change: Takes its text and returns the new one.
    """

    with path.open(encoding="utf-8", newline="") as file:
        text = file.read()
    changed = change(text)
    if changed != text:
        with path.open("w", encoding="utf-8", newline="") as file:
            file.write(changed)
