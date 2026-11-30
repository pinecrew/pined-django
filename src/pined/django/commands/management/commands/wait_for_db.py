import time
from collections.abc import Callable
from typing import override

from django.conf import settings
from django.core.cache import caches
from django.core.management.base import BaseCommand, CommandError, CommandParser
from django.db import DEFAULT_DB_ALIAS, Error, connections
from django.db.migrations.executor import MigrationExecutor


class Command(BaseCommand):
    """
    Wait until the databases and caches answer.

    The first step of a container's start-up sequence, which otherwise
    races whatever brings the services up next to it.
    """

    help = "Wait for databases, caches and, optionally, migrations"
    # The checks may query the database this command is waiting for.
    requires_system_checks = ()

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--database",
            action="append",
            dest="databases",
            metavar="ALIAS",
            help="Database alias to wait for; repeat for several. Every one in DATABASES by default",
        )
        parser.add_argument(
            "--cache",
            action="append",
            dest="caches",
            metavar="ALIAS",
            help="Cache alias to wait for; repeat for several. Every one in CACHES by default",
        )
        parser.add_argument(
            "--migrations",
            nargs="*",
            metavar="ALIAS",
            help=f"Also wait until every migration is applied, on the databases named or on {DEFAULT_DB_ALIAS!r}",
        )
        parser.add_argument("--timeout", type=float, help="Seconds to wait in all before failing; forever by default")
        parser.add_argument("--interval", type=float, default=1.0, help="Seconds between attempts")

    @override
    def handle(self, *args, **options) -> None:
        self.interval: float = options["interval"]
        timeout: float | None = options["timeout"]
        self.deadline = None if timeout is None else time.monotonic() + timeout

        for alias in options["databases"] or list(settings.DATABASES):
            self.wait(f"database {alias!r}", lambda alias=alias: self.probe_database(alias))

        for alias in options["caches"] or list(settings.CACHES):
            self.wait(f"cache {alias!r}", lambda alias=alias: self.probe_cache(alias))

        if (migrations := options["migrations"]) is not None:
            for alias in migrations or [DEFAULT_DB_ALIAS]:
                self.wait(f"migrations on {alias!r}", lambda alias=alias: self.probe_migrations(alias))

    def wait(self, name: str, check: Callable[[], str | None]) -> None:
        """
        Calls `check` until it reports nothing wrong.

        Args:
            name: What is waited for, in the output.
            check: Returns why it is not ready yet, or `None` once it is.

        Raises:
            CommandError: When `--timeout` runs out first.
        """

        while (reason := check()) is not None:
            if self.deadline is not None and time.monotonic() + self.interval > self.deadline:
                msg = f"{name} is not ready: {reason}"
                raise CommandError(msg)
            self.stdout.write(f"Waiting for {name}: {reason}")
            time.sleep(self.interval)
        self.stdout.write(self.style.SUCCESS(f"{name.capitalize()} is ready"))

    @staticmethod
    def probe_database(alias: str) -> str | None:
        """
        Connects to the database.

        Args:
            alias: Key in `DATABASES`.

        Returns:
            The connection error, or `None`.
        """

        # Only the errors Django wraps a driver's own in: a missing driver or
        # a mistyped `ENGINE` will not fix itself by waiting.
        try:
            connections[alias].ensure_connection()
        except Error as err:
            return str(err)
        return None

    @staticmethod
    def probe_cache(alias: str) -> str | None:
        """
        Reads a key from the cache.

        Args:
            alias: Key in `CACHES`.

        Returns:
            The error the read raised, or `None`.
        """

        # A backend raises whatever its client library does, and they share
        # no base class to catch instead.
        try:
            caches[alias].get("pined-django:wait_for_db")
        except Exception as err:  # noqa: BLE001
            return str(err)
        return None

    @staticmethod
    def probe_migrations(alias: str) -> str | None:
        """
        Compares the applied migrations with the ones on disk.

        For a process that starts beside the one running `migrate`, such as
        a task worker, and must not touch tables still being changed.

        Args:
            alias: Key in `DATABASES`.

        Returns:
            How many migrations are left, or `None`.
        """

        try:
            executor = MigrationExecutor(connections[alias])
            plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        except Error as err:
            return str(err)
        return f"{len(plan)} not applied" if plan else None
