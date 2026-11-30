"""
`wait_for_db` — databases, caches and migrations, until they answer.
"""

import io
from typing import Any

import pytest
from django.core.cache.backends.locmem import LocMemCache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, connections
from django.test import override_settings

from pined.django.commands.management.commands.wait_for_db import Command


class BrokenCache(LocMemCache):
    """
    A cache whose server is not up yet.
    """

    def get(self, *args, **kwargs) -> Any:
        """
        Fails the way a client library does, with an error of its own.
        """

        raise ConnectionRefusedError("cache is down")


def run(*arguments: str) -> str:
    """
    Run the command and hand back what it wrote.
    """

    out = io.StringIO()
    call_command("wait_for_db", "--interval", "0", *arguments, stdout=out)
    return out.getvalue()


@pytest.mark.django_db
def test_everything_up_passes_at_once() -> None:
    """
    Every database and cache is checked when none is named.
    """

    out = run("--migrations")

    assert "Database 'default' is ready" in out
    assert "Cache 'default' is ready" in out
    assert "Migrations on 'default' is ready" in out
    assert "Waiting" not in out


def test_retries_until_the_check_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    A refused connection is waited out, not reported as a failure.
    """

    answers = iter(["refused", "refused", None])
    monkeypatch.setattr(Command, "probe_database", staticmethod(lambda _: next(answers)))

    out = run("--cache", "default")

    assert out.count("Waiting for database 'default': refused") == 2
    assert "Database 'default' is ready" in out


def test_timeout_fails_with_the_last_reason(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Waiting forever is the default, not the only choice.
    """

    monkeypatch.setattr(Command, "probe_database", staticmethod(lambda _: "refused"))

    with pytest.raises(CommandError, match="database 'default' is not ready: refused"):
        run("--timeout", "0")


def test_a_connection_error_is_a_reason_to_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    Django's own wrapper of the driver's error is the one waited out.
    """

    def refuse() -> None:
        raise OperationalError("connection refused")

    monkeypatch.setattr(connections["default"], "ensure_connection", refuse)

    assert Command.probe_database("default") == "connection refused"


def test_a_cache_error_is_a_reason_to_wait() -> None:
    """
    Whatever the client library raises, since there is no common base.
    """

    with override_settings(CACHES={"default": {"BACKEND": f"{__name__}.BrokenCache"}}):
        assert Command.probe_cache("default") == "cache is down"


@pytest.mark.django_db
def test_unapplied_migrations_are_counted(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    `--migrations` waits for another container's `migrate`.
    """

    monkeypatch.setattr("django.db.migrations.executor.MigrationExecutor.migration_plan", lambda *_: ["one", "two"])

    assert Command.probe_migrations("default") == "2 not applied"


def test_only_the_named_aliases_are_checked(monkeypatch: pytest.MonkeyPatch) -> None:
    """
    `--cache` narrows the caches, and leaves the databases to their default.
    """

    checked = []
    monkeypatch.setattr(Command, "probe_database", staticmethod(lambda alias: checked.append(("db", alias))))
    monkeypatch.setattr(Command, "probe_cache", staticmethod(lambda alias: checked.append(("cache", alias))))

    locmem = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    with override_settings(CACHES={"default": locmem, "sessions": locmem}):
        run("--cache", "sessions")

    assert checked == [("db", "default"), ("cache", "sessions")]
