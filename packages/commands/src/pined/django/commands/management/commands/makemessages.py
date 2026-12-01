"""
Django's `makemessages`, configured from `pyproject.toml`.

A project with a `makemessages` of its own subclasses this command rather
than Django's.

Example:
    ```python
    from pined.django.commands.management.commands import makemessages


    class Command(makemessages.Command):
        msgmerge_options = ["-q", "--backup=none", "--no-fuzzy-matching", "--update"]
    ```
"""

import os
from pathlib import Path
from typing import override

from django.conf import settings
from django.core.management.base import CommandError
from django.core.management.commands import makemessages

from pined.django.commands.config import TABLE, ConfigError, DomainConfig, MakemessagesConfig, load_config
from pined.django.commands.po import clean, normalize_locations, rewrite, unfuzzy

WINDOWS = os.name == "nt"
"""
Whether `#:` references come out with backslashes; a constant, for a test on
another system to patch.
"""


class Command(makemessages.Command):
    """
    Django's `makemessages`, configured from `[tool.pined-django.makemessages]`.

    Without the table the command is Django's, but for the template: its
    header is not `fuzzy`, and so neither is that of a new catalog, which
    then survives `msgattrib --clear-fuzzy --empty`. An app's command takes
    the place of Django's own whatever the order of `INSTALLED_APPS`, so no
    patching is needed.
    """

    config: MakemessagesConfig
    base: Path

    @override
    def handle(self, *args, **options) -> None:
        try:
            self.config, self.base = load_config(Path.cwd())
        except ConfigError as error:
            raise CommandError(str(error)) from error

        # On the instance, as Django itself does: it then adds what
        # `--no-wrap` and `--no-location` ask for to copies of these.
        for name in ("xgettext_options", "msgmerge_options", "msguniq_options", "msgattrib_options"):
            if (value := getattr(self.config, name)) is not None:
                setattr(self, name, list(value))

        # Django has no flag to turn it off, so the table can only turn it on.
        options["no_obsolete"] = options["no_obsolete"] or self.config.get_no_obsolete()
        domain = self.config.domains.get(options["domain"], DomainConfig())
        if options["extensions"] is None and domain.extensions is not None:
            options["extensions"] = list(domain.extensions)
        super().handle(*args, **options)

    @override
    def find_files(self, root: str) -> list[makemessages.TranslatableFile]:
        roots = self.config.domains.get(self.domain, DomainConfig()).roots
        if root == os.curdir and roots is not None:
            found: dict[str, makemessages.TranslatableFile] = {}
            where = f"{self.base / 'pyproject.toml'}: {TABLE}.domains.{self.domain}.roots"
            for configured in roots:
                for file in super().find_files(self.walkable(self.base / configured, where)):
                    found.setdefault(file.path, file)
            files = sorted(found.values())
        else:
            files = super().find_files(root)
        if self.config.locale_paths_first and self.settings_available:
            # To the first `LOCALE_PATHS` entry whose parent holds the file:
            # Django tries the `locale` directories it came across on the way
            # down first. A path holds another by its parts, where Django
            # compares strings and `/app/tmsx` passes for being under
            # `/app/tms`. `abspath`, as Django has it: `resolve` would follow
            # symlinks Django does not.
            parents = [Path(os.path.abspath(path)) for path in settings.LOCALE_PATHS]  # noqa: PTH100
            for file in files:
                directory = Path(os.path.abspath(file.dirpath))  # noqa: PTH100
                file.locale_dir = next(
                    (str(path) for path in parents if directory.is_relative_to(path.parent)), file.locale_dir
                )
        return files

    @staticmethod
    def walkable(root: Path, where: str) -> str:
        """
        A configured root as `find_files` can take it.

        Django walks `.` and so expects every path to start with `./`: it cuts
        the first two characters off without looking, and a template error
        would then name `s/templates/page.html` for `tms/templates/page.html`.

        Args:
            root: An absolute directory.
            where: The file and the key the root came from, for the error.

        Returns:
            `./` and the path from the current directory.

        Raises:
            CommandError: The root is not under the current directory, or is
                not a directory: Django would walk nothing there, and
                `no-obsolete` would then drop the translations of whatever it
                holds.
        """

        try:
            relpath = os.path.relpath(root)
        except ValueError:  # another drive, on Windows
            relpath = str(root)
        if Path(relpath).is_absolute() or Path(relpath).parts[:1] == (os.pardir,):
            msg = f"{root} is not under the current directory, and makemessages walks only that"
            raise CommandError(msg)
        if not root.is_dir():
            msg = f"{where}: {relpath} is not a directory"
            raise CommandError(msg)
        # `os.path`, as Django wants a `str`.
        return os.curdir if relpath == os.curdir else os.path.join(os.curdir, relpath)  # noqa: PTH118

    @override
    def build_potfiles(self) -> list[str]:
        potfiles = super().build_potfiles()
        for potfile in potfiles:
            # A new catalog is Django's copy of the template: without the
            # `fuzzy` flag on its header, `msgattrib --clear-fuzzy --empty`
            # no longer wipes that header out whole, `charset` and all.
            rewrite(Path(potfile), unfuzzy)
            if WINDOWS:
                rewrite(Path(potfile), normalize_locations)
        return potfiles

    @override
    def write_po_file(self, potfile: str, locale: str) -> None:
        super().write_po_file(potfile, locale)
        if self.config.clean:
            pofile = Path(potfile).parent / locale / "LC_MESSAGES" / f"{self.domain}.po"
            rewrite(pofile, lambda text: clean(text, self.config.get_clutter()))
