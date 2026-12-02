"""
Check gettext catalogs, and fix what needs no translator.

Free of Django, so that the `pined-translate-check` script runs without a
settings module; the `translate_check` command is a thin layer over it.
"""

import argparse
import codecs
import re
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import polib

from pined.django.commands.config import TABLE, ConfigError, FailOnKind, MakemessagesConfig, load_config
from pined.django.commands.po import clean, rewrite

PRUNED = (".venv", ".git", "node_modules")
"""
Directories never looked into: the catalogs there are someone else's.
"""

NPLURALS = re.compile(r"nplurals\s*=\s*(\d+)")


class Stream(Protocol):
    """
    Where the report goes: a text file, or the `OutputWrapper` of a command.
    """

    def write(self, text: str, /) -> object:
        """
        Write the text as it is.

        Args:
            text: Lines, each ending in a newline.
        """

        ...


@dataclass(frozen=True)
class Report:
    """
    The findings of one catalog.

    Attributes:
        path: The catalog.
        locale: The directory above `LC_MESSAGES`, `None` for a file
            elsewhere.
        clutter: Names of the noisy headers it has, in the order of
            `MakemessagesConfig.get_clutter`.
        header_broken: No metadata entry, or no `charset=` in it; a person
            mends it, as `makemessages` no longer makes one.
        findings: Line numbers of the entries behind each finding for a
            translator.
        unreadable: Why the catalog could not be read, `None` when it was;
            an unreadable catalog has no other findings.
    """

    path: Path
    locale: str | None
    clutter: list[str]
    header_broken: bool
    findings: dict[FailOnKind, list[int]]
    unreadable: str | None = None

    def failed(self, config: MakemessagesConfig, *, fixed: bool) -> bool:
        """
        Whether the catalog fails the check.

        Args:
            config: Holds `fail-on`.
            fixed: `--fix` dropped the clutter, as a fresh read of the
                catalog confirms.

        Returns:
            `True` for an unreadable catalog, clutter left in place, a broken
            header, or a finding `fail-on` names for the locale.
        """

        if self.unreadable or (self.clutter and not fixed) or self.header_broken:
            return True
        return any(self.findings[kind] for kind in config.fail_on_for(self.locale))


def read(path: Path) -> polib.POFile | str:
    """
    Parse a catalog, if Django would take it.

    Django takes `.po` files only in UTF-8 and without a byte order mark;
    `polib`, told the encoding, would choke on the first and keep the second.

    Args:
        path: The catalog.

    Returns:
        The catalog, or why it could not be read.
    """

    data = path.read_bytes()
    if data.startswith(codecs.BOM_UTF8):
        return "starts with a byte order mark"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as error:
        return f"not UTF-8 at byte {error.start}"
    try:
        return polib.pofile(str(path), encoding="utf-8")
    except OSError as error:
        return str(error)


def check_file(path: Path, clutter: Sequence[str]) -> Report:
    """
    Find what is wrong with a catalog, changing nothing.

    A message with every form empty is untranslated, one with only some of
    them empty is a partial plural: gettext looks at `msgstr[0]` alone, and a
    Russian reader of an empty `msgstr[2]` sees the English "5 orders". The
    number of forms comes from `Plural-Forms`, or, without it, from the
    highest index the message has. A fuzzy message is only fuzzy:
    `compilemessages` leaves it out whatever its forms.

    A catalog Django would not take, one not in UTF-8 or with a byte order
    mark, is reported unreadable rather than read, and so is one `polib`
    cannot parse: one bad file must not hide the report on the others.

    Args:
        path: The catalog.
        clutter: Names of the noisy headers.

    Returns:
        The findings.
    """

    locale = path.parent.parent.name if path.parent.name == "LC_MESSAGES" else None
    findings: dict[FailOnKind, list[int]] = {kind: [] for kind in FailOnKind}
    catalog = read(path)
    if isinstance(catalog, str):
        return Report(path, locale, clutter=[], header_broken=False, findings=findings, unreadable=catalog)
    nplurals = int(match[1]) if (match := NPLURALS.search(catalog.metadata.get("Plural-Forms", ""))) else None
    for entry in catalog:
        if entry.obsolete:
            continue
        forms = entry.msgstr_plural if entry.msgid_plural else {0: entry.msgstr}
        count = (nplurals or max(forms, default=0) + 1) if entry.msgid_plural else 1
        empty = sum(not forms.get(index) for index in range(count))
        if entry.fuzzy:
            kind = FailOnKind.FUZZY
        elif empty == count:
            kind = FailOnKind.UNTRANSLATED
        elif empty:
            kind = FailOnKind.PARTIAL_PLURAL
        else:
            continue
        # polib counts lines from one, but numbers the first entry of a file
        # without a metadata entry 0.
        findings[kind].append(entry.linenum or 1)
    return Report(
        path=path,
        locale=locale,
        clutter=[name for name in clutter if name in catalog.metadata],
        header_broken="charset=" not in catalog.metadata.get("Content-Type", ""),
        findings=findings,
    )


def find_catalogs(roots: Iterable[Path]) -> list[Path]:
    """
    Every `.po` file under the roots, `PRUNED` left out.

    Args:
        roots: Directories to walk; a `.po` file among them is taken as is.

    Returns:
        The catalogs, sorted, each once.
    """

    found: set[Path] = set()
    for root in roots:
        if root.suffix == ".po" and root.is_file():
            found.add(root)
            continue
        for directory, dirnames, filenames in root.walk():
            dirnames[:] = [name for name in dirnames if name not in PRUNED]
            found.update(directory / name for name in filenames if name.endswith(".po"))
    return sorted(found)


def describe(report: Report, *, verbose: bool) -> str:
    """
    The lines the report gives a catalog.

    Args:
        report: Its findings.
        verbose: Add a line for every message behind the counts.

    Returns:
        The lines, each ending in a newline; nothing for a catalog without
        findings.
    """

    parts = [f"unreadable ({report.unreadable})"] if report.unreadable else []
    parts += [f"clutter ({', '.join(report.clutter)})"] if report.clutter else []
    parts += ["header broken"] if report.header_broken else []
    parts += [f"{kind}: {len(lines)}" for kind, lines in report.findings.items() if lines]
    if not parts:
        return ""
    lines = [f"{report.path}: {', '.join(parts)}\n"]
    if verbose:
        found = sorted((line, kind) for kind, numbers in report.findings.items() for line in numbers)
        lines += [f"  {report.path}:{line}: {kind}\n" for line, kind in found]
    return "".join(lines)


def run(roots: Sequence[Path], *, fix: bool, verbose: bool, stdout: Stream, stderr: Stream) -> int:
    """
    Read the table, check every catalog and report.

    Args:
        roots: Where to look; `catalogs`, else the current directory, when
            empty.
        fix: Drop the clutter.
        verbose: Add a line for every message behind the counts.
        stdout: Where the report goes.
        stderr: Where the warnings and errors go.

    Returns:
        0 when every catalog passes, 1 when one does not, 2 when a root is
        not there.

    Raises:
        ConfigError: The table is wrong.
    """

    config, base = load_config(Path.cwd())
    pyproject = base / "pyproject.toml"
    where = "" if roots else f"{pyproject}: {TABLE}.catalogs: "
    roots = roots or [base / catalog for catalog in config.catalogs or ()] or [Path()]
    for root in roots:
        if not (root.is_dir() or (root.suffix == ".po" and root.is_file())):
            stderr.write(f"{where}{root} is neither a directory nor a .po file\n")
            return 2

    failed = False
    locales = set()
    for path in find_catalogs(roots):
        report = check_file(path, config.get_clutter())
        fixed = False
        if fix and report.clutter:
            rewrite(path, lambda text: clean(text, config.get_clutter()))
            # Trust, but verify: polib finds the clutter, our own parser
            # drops it, and where the two disagree the clutter stays.
            left = check_file(path, config.get_clutter()).clutter
            fixed = not left
            if left:
                stderr.write(f"{path}: --fix left the clutter in place ({', '.join(left)})\n")
        if lines := describe(report, verbose=verbose):
            stdout.write(lines)
        failed = report.failed(config, fixed=fixed) or failed
        locales.add(report.locale)

    for locale in config.fail_on:
        if locale != "*" and locale not in locales:
            stderr.write(f"warning: {pyproject}: {TABLE}.fail-on.{locale}: no catalog of this locale\n")

    return int(failed)


def add_arguments(parser: argparse.ArgumentParser) -> None:
    """
    The arguments the script and the command share.

    Args:
        parser: The parser to add them to.
    """

    parser.add_argument(
        "roots",
        nargs="*",
        type=Path,
        help="Catalogs, or directories to look for them in; `catalogs` of the table, else the current one, by default",
    )
    parser.add_argument("--fix", action="store_true", help="Remove clutter")


def main(argv: Sequence[str] | None = None) -> int:
    """
    The `pined-translate-check` script.

    Args:
        argv: The arguments, `sys.argv` without the program by default.

    Returns:
        The exit code: 0, 1 when a catalog fails, 2 for a bad table or a root
        that is not there.
    """

    parser = argparse.ArgumentParser(description="Check gettext catalogs, and fix what needs no translator.")
    add_arguments(parser)
    parser.add_argument("-v", "--verbose", action="store_true", help="Show where the messages behind the counts are")
    args = parser.parse_args(argv)
    try:
        return run(args.roots, fix=args.fix, verbose=args.verbose, stdout=sys.stdout, stderr=sys.stderr)
    except ConfigError as error:
        sys.stderr.write(f"{error}\n")
        return 2


if __name__ == "__main__":
    sys.exit(main())
