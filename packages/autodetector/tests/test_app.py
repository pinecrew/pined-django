"""
The app with nothing registered.

A project that installs the app and leaves `PINED["MIGRATION_GENERATORS"]`
unset gets django's migrations exactly as they were.
"""

import pytest
from django.core.management import call_command, get_commands

from pined.django.autodetector import generators


@pytest.mark.parametrize("name", ["makemigrations", "migrate"])
def test_the_command_is_djangos_own(name: str) -> None:
    """
    `"pined.django.autodetector"` in `INSTALLED_APPS` provides no command of
    that name.
    """

    assert get_commands()[name] == "django.core"


def test_an_unset_setting_gives_an_empty_registry() -> None:
    """
    Nothing is registered unless `PINED["MIGRATION_GENERATORS"]` says so.
    """

    assert generators.registry().entries == {}


def test_the_app_still_checks_out() -> None:
    """
    The app registry loads and `check` passes.
    """

    call_command("check")
