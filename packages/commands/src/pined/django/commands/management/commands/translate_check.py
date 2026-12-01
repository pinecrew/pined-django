import sys
from typing import override

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pined.django.commands import translate_check
from pined.django.commands.config import ConfigError


class Command(BaseCommand):
    """
    Check gettext catalogs, and fix what needs no translator.

    The `pined-translate-check` script as a command, for a project that runs
    its checks through `manage.py`. `-v 2` is the script's `--verbose`.
    """

    help = "Check gettext catalogs, and fix what needs no translator"
    # Catalogs are files on disk; the project around them need not be sound.
    requires_system_checks = ()

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        translate_check.add_arguments(parser)

    @override
    def handle(self, *args, **options) -> None:
        try:
            code = translate_check.run(
                options["roots"],
                fix=options["fix"],
                verbose=options["verbosity"] > 1,
                stdout=self.stdout,
                stderr=self.stderr,
            )
        except ConfigError as error:
            raise CommandError(str(error), returncode=2) from error
        if code:
            sys.exit(code)
