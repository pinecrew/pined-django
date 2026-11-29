from typing import override

from django.apps import AppConfig
from django.core import checks


class Config(AppConfig):
    name = "pined.django"
    label = "pined"
    verbose_name = "Pined-Django"

    @override
    def ready(self) -> None:
        """
        Wrap django's migration autodetector with the registered generators.

        See `pined.django.db.autodetector` for what that means, and why it
        happens here rather than in a management command of its own.
        """
        from pined.django.db.autodetector import check_generators, install

        install()
        checks.register(check_generators, checks.Tags.models)
