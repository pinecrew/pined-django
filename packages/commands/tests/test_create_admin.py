"""
`create_admin` — the superuser a start-up sequence makes for itself.
"""

import argparse
import io
from collections.abc import Iterator

import pytest
from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import User
from django.core.management import call_command
from django.db import OperationalError, connection, models
from django.test.utils import isolate_apps

from pined.django.commands.management.commands.create_admin import Command


def run(**options: str) -> str:
    """
    Run the command, with the credentials spelled out, and hand back
    whatever it wrote.
    """

    out = io.StringIO()
    call_command("create_admin", stdout=out, **{"username": "root", "password": "s3cret", "email": "a@b.c"} | options)
    return out.getvalue()


@pytest.mark.django_db
def test_the_user_is_created() -> None:
    """
    The superuser lands, and the command says which one it is.
    """

    reported = run()
    user = User.objects.get(username="root")

    assert f"pk={user.pk}" in reported
    assert user.is_superuser


@pytest.mark.django_db
def test_running_it_twice_is_not_an_error() -> None:
    """
    A start-up sequence runs every time the container does.

    The second run reports the collision and stops there — raising would
    take a deployment down over a database that is already in the state
    it was asked for. The collision is rolled back to a savepoint, so the
    transaction around the sequence survives it.
    """

    run()

    assert "IntegrityError" in run()
    assert User.objects.filter(username="root").count() == 1
    assert User.objects.filter(username="other").count() == 0

    run(username="other")

    assert User.objects.filter(username="other").count() == 1


@pytest.mark.django_db
def test_a_database_that_cannot_hold_a_user_is_an_error() -> None:
    """
    An unmigrated database is not "the user is already there".

    It used to be reported the same way, and the command exited 0 — so a
    deployment carried on believing it had an admin.
    """

    with connection.cursor() as cursor:
        cursor.execute("DROP TABLE auth_user")

    with pytest.raises(OperationalError):
        run()


@pytest.fixture
def email_user() -> Iterator[tuple[type[AbstractBaseUser], type[AbstractBaseUser]]]:
    """
    Two user models keyed by email: one with no `username` at all, one
    with a `username` required on its own.

    Kept to a registry of their own, or the real `auth` app gains two models
    with no migration behind them.
    """

    with isolate_apps("django.contrib.auth"):

        class EmailUser(AbstractBaseUser):
            email = models.EmailField(unique=True)
            USERNAME_FIELD = "email"

            class Meta:
                app_label = "auth"

        class EmailUserWithUsername(AbstractBaseUser):
            email = models.EmailField(unique=True)
            username = models.CharField(max_length=150)
            USERNAME_FIELD = "email"
            REQUIRED_FIELDS = ["username"]

            class Meta:
                app_label = "auth"

        yield EmailUser, EmailUserWithUsername


def parse(model: type[AbstractBaseUser], *arguments: str) -> argparse.Namespace:
    """
    Parse `arguments` the way the command would for `model`.
    """

    class ForModel(Command):
        def get_model(self) -> type[AbstractBaseUser]:
            return model

    return ForModel().create_parser("manage.py", "create_admin").parse_args(arguments)


@pytest.mark.parametrize("flag", ["-u", "--username", "-e", "--email"])
def test_username_names_the_username_field_whatever_it_is(
    email_user: tuple[type[AbstractBaseUser], type[AbstractBaseUser]], flag: str
) -> None:
    """
    A start-up script outlives a move from a username to an email model.
    """

    without_username, _ = email_user
    options = parse(without_username, flag, "a@b.c", "-p", "x")

    assert options.email == "a@b.c"
    assert not hasattr(options, "username")


def test_a_username_field_of_its_own_keeps_its_flag(
    email_user: tuple[type[AbstractBaseUser], type[AbstractBaseUser]],
) -> None:
    """
    Where `username` is a required field, the alias steps aside.
    """

    _, with_username = email_user
    options = parse(with_username, "-e", "a@b.c", "-u", "root", "-p", "x")

    assert (options.email, options.username) == ("a@b.c", "root")
