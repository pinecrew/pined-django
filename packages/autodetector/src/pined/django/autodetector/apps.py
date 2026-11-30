from typing import override

from django.apps import AppConfig
from django.core import checks


class Config(AppConfig):
    name = "pined.django.autodetector"
    label = "pined_autodetector"
    verbose_name = "Pined-Django autodetector"

    @override
    def ready(self) -> None:
        """
        Wrap django's migration autodetector with the registered generators.

        See `pined.django.autodetector.generators` for what that means, and
        why it happens here rather than in a management command of its own.
        """
        from pined.django.autodetector.generators import check_generators, install

        install()
        checks.register(check_generators, checks.Tags.models)
