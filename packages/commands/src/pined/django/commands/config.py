"""
The `[tool.pined-django.makemessages]` table of `pyproject.toml`.

Shared by `makemessages` and `translate_check`, and so free of Django: the
console script reads the same table without a settings module to load.

Example:
    ```toml
    [tool.pined-django.makemessages]
    msgmerge-options = ["-q", "--previous", "--no-fuzzy-matching"]
    clean = true
    catalogs = ["locale", "mst"]
    fail-on."*" = ["untranslated", "partial-plural", "fuzzy"]

    [tool.pined-django.makemessages.domains.django]
    roots = ["mst", "tms"]
    ```
"""

import tomllib
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import NoneType
from typing import Any, Self, get_args, get_origin, get_type_hints

TABLE = "tool.pined-django.makemessages"

CLUTTER = ("POT-Creation-Date", "Report-Msgid-Bugs-To", "X-Generator")
"""
Header entries that change on every run and tell a reviewer nothing.
"""


class FailOnKind(StrEnum):
    """
    A finding for a translator, as `fail-on` names it.
    """

    UNTRANSLATED = "untranslated"
    PARTIAL_PLURAL = "partial-plural"
    FUZZY = "fuzzy"


class ConfigError(ValueError):
    """
    The table is not what this package can read.

    Raised on the first problem found, as `<path>: <key>: <problem>`: the file,
    the dotted key from the document's root, and what is wrong there.
    """

    def __init__(self, where: str | Path, problem: str) -> None:
        """
        Compose the message out of where the problem is and what it is.

        Args:
            where: Dotted key from the document's root, or the file.
            problem: What is wrong there.
        """

        super().__init__(f"{where}: {problem}")


class Config:
    """
    A table of the configuration that builds itself out of a dictionary.

    A subclass is a frozen dataclass. A key is the name of a field with `_`
    written as `-`; the annotation says what the value must be.
    """

    @classmethod
    def keys(cls) -> dict[str, Any]:
        """
        What the table accepts.

        Returns:
            Annotations by key.
        """

        return {name.replace("_", "-"): hint for name, hint in get_type_hints(cls).items()}

    @classmethod
    def from_dict(cls, table: object, key: str = TABLE) -> Self:
        """
        Build an instance out of a table, checking each value.

        Args:
            table: The table, as the TOML parser gave it.
            key: Dotted key of the table from the document's root, for
                errors.

        Returns:
            The instance, with defaults for the keys the table has not.

        Raises:
            ConfigError: A key or a value in the table is wrong.
        """

        if not isinstance(table, dict):
            raise ConfigError(key, "must be a table")
        hints = cls.keys()
        values = {}
        for name, value in table.items():
            dotted = f"{key}.{name}"
            if name not in hints:
                raise ConfigError(dotted, "unknown key")
            values[name.replace("-", "_")] = check(value, hints[name], dotted)
        return cls(**values)


@dataclass(frozen=True)
class DomainConfig(Config):
    """
    What `makemessages` does differently for one gettext domain.

    `None` leaves the field to Django.

    Attributes:
        extensions: Extensions to look at when `-e` is not given, with or
            without the leading dot.
        roots: Directories to look for messages in instead of the current
            one, as written: a relative one is from the directory of the
            `pyproject.toml`.
    """

    extensions: tuple[str, ...] | None = None
    roots: tuple[Path, ...] | None = None


@dataclass(frozen=True)
class MakemessagesConfig(Config):
    """
    The table, parsed.

    The defaults are stock Django: no table at all gives an instance built
    without arguments.

    Attributes:
        xgettext_options: Replace `Command.xgettext_options`; `None` leaves
            Django's.
        msgmerge_options: Replace `Command.msgmerge_options`; `None` leaves
            Django's.
        msguniq_options: Replace `Command.msguniq_options`; `None` leaves
            Django's.
        msgattrib_options: Replace `Command.msgattrib_options`; `None` leaves
            Django's.
        no_obsolete: Run `msgattrib` on every catalog, as `--no-obsolete`
            does; `None` when not written, see `get_no_obsolete`.
        domains: Settings per gettext domain.
        locale_paths_first: Write messages of a file to the first
            `LOCALE_PATHS` entry whose parent holds it.
        clean: Strip the clutter from the catalogs `makemessages` writes.
        clutter: Header entries `clean` and `translate_check` strip.
        extend_clutter: Header entries to strip on top of `clutter`.
        catalogs: Where `translate_check` looks when given no paths, as
            written: a relative one is from the directory of the
            `pyproject.toml`.
        fail_on: Findings that fail `translate_check`, per locale, `"*"`
            for the rest.
    """

    xgettext_options: tuple[str, ...] | None = None
    msgmerge_options: tuple[str, ...] | None = None
    msguniq_options: tuple[str, ...] | None = None
    msgattrib_options: tuple[str, ...] | None = None
    no_obsolete: bool | None = None
    domains: Mapping[str, DomainConfig] = field(default_factory=dict)
    locale_paths_first: bool = False
    clean: bool = False
    clutter: tuple[str, ...] = CLUTTER
    extend_clutter: tuple[str, ...] = ()
    catalogs: tuple[Path, ...] | None = None
    fail_on: Mapping[str, tuple[FailOnKind, ...]] = field(default_factory=dict)

    def get_no_obsolete(self) -> bool:
        """
        Whether to run `msgattrib` on every catalog.

        Returns:
            `no_obsolete` when written; otherwise whether `msgattrib_options`
            is, since `msgattrib` runs only under `--no-obsolete` and so its
            options imply it.
        """

        if self.no_obsolete is not None:
            return self.no_obsolete
        return self.msgattrib_options is not None

    def get_clutter(self) -> tuple[str, ...]:
        """
        Header entries to strip.

        Returns:
            `clutter` and `extend_clutter` together, sorted, repeats dropped.
        """

        return tuple(sorted({*self.clutter, *self.extend_clutter}))

    def fail_on_for(self, locale: str | None) -> tuple[FailOnKind, ...]:
        """
        Findings that fail `translate_check` for a catalog of `locale`.

        Args:
            locale: The catalog's locale, `None` for a file outside
                `<locale>/LC_MESSAGES`.

        Returns:
            The locale's own entry, else the `"*"` one, else every finding.
        """

        if locale is not None and locale in self.fail_on:
            return self.fail_on[locale]
        return self.fail_on.get("*", tuple(FailOnKind))


def load_config(start: Path) -> tuple[MakemessagesConfig, Path]:
    """
    Find, parse and check the table.

    Args:
        start: Directory to start the search from.

    Returns:
        The configuration and the directory its relative paths are from: that
        of the `pyproject.toml`, or the defaults and `start` when no file has
        the table.

    Raises:
        ConfigError: The table or a file on the way to it is wrong.
    """

    found = find(start)
    if found is None:
        return MakemessagesConfig(), start.resolve()
    path, table = found
    try:
        return MakemessagesConfig.from_dict(table), path.parent
    except ConfigError as error:
        raise ConfigError(path, str(error)) from None


def find(start: Path) -> tuple[Path, object] | None:
    """
    The first `pyproject.toml` with the table, from `start` up.

    A file without the table is passed over, as ruff does: the root of a uv
    workspace does not hide the table of a project under it.

    Args:
        start: Directory to start from, walking up to the filesystem root.

    Returns:
        The file and its table, not yet checked, or `None` when no file has
        one.

    Raises:
        ConfigError: A file on the way is not TOML, and so cannot tell.
    """

    start = start.resolve()
    for directory in (start, *start.parents):
        path = directory / "pyproject.toml"
        if not path.is_file():
            continue
        try:
            with path.open("rb") as file:
                table: object = tomllib.load(file)
        except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
            raise ConfigError(path, f"not valid TOML: {error}") from error
        for part in TABLE.split("."):
            if not isinstance(table, dict) or part not in table:
                break
            table = table[part]
        else:
            return path, table
    return None


def check(value: object, hint: Any, key: str) -> Any:
    """
    Check a value against the annotation of its field, and convert it.

    Args:
        value: The value, as the TOML parser gave it.
        hint: The annotation: `bool`, a `Config`, a `Mapping` or a
            `tuple[..., ...]` of strings, paths or findings, or any of them
            `| None`.
        key: Dotted key of the value.

    Returns:
        The value as the field holds it: nested tables built, paths as
        `Path`, findings as `FailOnKind`.

    Raises:
        ConfigError: The value is of the wrong type, or names an unknown
            finding.
    """

    if NoneType in get_args(hint):  # TOML has no null: `X | None` is given as X
        hint, _ = get_args(hint)
    if isinstance(hint, type) and issubclass(hint, Config):
        return hint.from_dict(value, key)
    if get_origin(hint) is Mapping:
        if not isinstance(value, dict):
            raise ConfigError(key, "must be a table")
        _, item_hint = get_args(hint)
        return {name: check(item, item_hint, f"{key}.{name}") for name, item in value.items()}
    if hint is bool:
        if not isinstance(value, bool):
            raise ConfigError(key, "must be true or false")
        return value

    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(key, "must be an array of strings")
    item_type, _ = get_args(hint)
    if item_type is FailOnKind and (unknown := [item for item in value if item not in FailOnKind]):
        raise ConfigError(key, f"unknown finding {unknown[0]!r}, expected one of {', '.join(FailOnKind)}")
    return tuple(map(item_type, value))
