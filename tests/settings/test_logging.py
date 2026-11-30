"""
`mixins.Logging` — the one mixin that builds something.

It turns a handful of fields into a whole `dictConfig`: one rotating
handler per file named in `log_files`, the handlers declared beside them,
an optional root logger, and a `NullHandler` for the loggers to be
silenced.
"""

import logging.config
import pathlib
import shutil
from typing import Any

import pytest
from pydantic import ValidationError
from pydantic_settings import SettingsConfigDict

from pined.django.settings import UNSET, DjangoSettings, UnsetType, mixins


class Settings(mixins.Logging, DjangoSettings):
    """
    `mixins.Logging` in the class `configure` would have built for it.
    """

    model_config = SettingsConfigDict(env_prefix="PINEDTEST_", env_file=None)


def build(logs_root: pathlib.Path | UnsetType = UNSET, **fields: Any) -> dict[str, Any]:
    """
    Assemble the settings the way a settings module would.
    """

    return Settings(logs_root=logs_root, **fields).model_dump(by_alias=True)


def test_nothing_set_leaves_django_alone() -> None:
    """
    Without anything to configure there is no configuration at all.
    """

    assert "LOGGING" not in build()


def test_the_whole_config(tmp_path: pathlib.Path) -> None:
    """
    Every field, and the `dictConfig` they add up to.

    One comparison for the lot: the single formatter, a handler per named
    logger plus one for the root, handler names, `filename`s under
    `logs_root`, the level everywhere it belongs, `handler_options` merged
    in, the `NullHandler` for the silenced, and the promise not to disturb
    the loggers django and its libraries have already made.
    """

    logs = tmp_path / "deep" / "logs"
    handler = {
        "class": "logging.handlers.RotatingFileHandler",
        "level": "DEBUG",
        "formatter": "verbose",
        "maxBytes": 1024,
        "backupCount": 3,
    }

    dumped = build(
        logs,
        log_files={"myapp.api": "api.log"},
        root_log_file="everything.log",
        ignored_loggers=["PIL"],
        log_level="DEBUG",
        handler_class="logging.handlers.RotatingFileHandler",
        handler_options={"maxBytes": 1024, "backupCount": 3},
        log_format="{message}",
        log_datefmt="%H:%M",
        logging_config="logging.config.dictConfig",
    )

    assert dumped["LOGGING"] == {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"verbose": {"style": "{", "format": "{message}", "datefmt": "%H:%M"}},
        "handlers": {
            "null": {"class": "logging.NullHandler"},
            "file:api.log": handler | {"filename": logs / "api.log"},
            "file:everything.log": handler | {"filename": logs / "everything.log"},
        },
        "loggers": {
            "myapp.api": {"handlers": ["file:api.log"], "level": "DEBUG", "propagate": False},
            "PIL": {"handlers": ["null"], "propagate": False},
        },
        "root": {"handlers": ["file:everything.log"], "level": "DEBUG"},
    }
    # `LOGGING_CONFIG` names the callable, and is nothing to do with the dict.
    assert dumped["LOGGING_CONFIG"] == "logging.config.dictConfig"
    assert logs.is_dir()


def test_what_is_left_out_stays_out(tmp_path: pathlib.Path) -> None:
    """
    No root file means django's own root logging is left where it was, and
    nothing to silence means no `NullHandler` to declare.
    """

    without_root = build(tmp_path, log_files={"myapp": "app.log"})["LOGGING"]

    assert "root" not in without_root
    assert "root" not in without_root["loggers"]

    without_ignored = build(tmp_path, root_log_file="app.log")["LOGGING"]

    assert "null" not in without_ignored["handlers"]


def test_the_directory_is_made_once_the_settings_are_built(tmp_path: pathlib.Path) -> None:
    """
    `logs_root` appears when the settings do, not when they are dumped.

    `dictConfig` opens every file as it goes, so the directory has to be
    there by the time django configures logging. Making it while building
    the config meant every `model_dump` wrote to disk — a diagnostic dump,
    a comparison in a test, a read-only container.
    """

    logs = tmp_path / "deep" / "logs"
    settings = Settings(logs_root=logs, root_log_file="everything.log")

    assert logs.is_dir()

    shutil.rmtree(logs)
    settings.model_dump(by_alias=True)

    assert not logs.exists()


def test_the_result_is_something_dictconfig_accepts(tmp_path: pathlib.Path) -> None:
    """
    The proof that all of the above adds up to a usable configuration.
    """

    config = build(
        tmp_path,
        log_handlers={"console": {"class": "logging.StreamHandler"}},
        log_files={"myapp.api": ["api.log", "console"], "audit": "api.log"},
        root_log_file="everything.log",
        ignored_loggers=["PIL"],
    )["LOGGING"]

    logging.config.dictConfig(config)

    try:
        logging.getLogger("myapp.api").info("hello")
        logging.getLogger("audit").info("from a library")
        assert (tmp_path / "api.log").read_text().count("\n") == 2
    finally:
        logging.config.dictConfig({"version": 1, "disable_existing_loggers": False})


def test_loggers_sharing_a_file_share_its_handler(tmp_path: pathlib.Path) -> None:
    """
    One file, one handler, however it is spelled and whoever writes it.

    Two rotating handlers on one file both roll it over at midnight, and
    the second deletes what the first rotated: a day of logs gone.
    """

    config = build(
        tmp_path,
        log_files={"myapp.actions": "actions.log", "audit": "./actions.log"},
        root_log_file="actions.log",
    )["LOGGING"]

    assert list(config["handlers"]) == ["file:actions.log"]
    assert config["loggers"]["myapp.actions"]["handlers"] == ["file:actions.log"]
    assert config["loggers"]["audit"]["handlers"] == ["file:actions.log"]
    assert config["root"]["handlers"] == ["file:actions.log"]


def test_a_logger_writes_to_several_places(tmp_path: pathlib.Path) -> None:
    """
    A list sends one logger to files and declared handlers alike.

    A declared handler takes the shared formatter and level unless it says
    otherwise.
    """

    config = build(
        tmp_path,
        log_handlers={"console": {"class": "logging.StreamHandler"}, "alerts": {"class": "x.Y", "level": "ERROR"}},
        log_files={"myapp": ["app.log", "console", "alerts", "app.log"], "myapp.jobs": "console"},
        root_log_file=["console"],
    )["LOGGING"]

    assert config["loggers"]["myapp"]["handlers"] == ["file:app.log", "console", "alerts"]
    assert config["loggers"]["myapp.jobs"]["handlers"] == ["console"]
    assert config["root"]["handlers"] == ["console"]
    assert set(config["handlers"]) == {"file:app.log", "console", "alerts"}
    assert config["handlers"]["console"] == {"class": "logging.StreamHandler", "level": "INFO", "formatter": "verbose"}
    assert config["handlers"]["alerts"]["level"] == "ERROR"


@pytest.mark.parametrize("name", ["null", "file:app.log"])
def test_a_declared_handler_cannot_take_a_generated_name(tmp_path: pathlib.Path, name: str) -> None:
    """
    Otherwise one would silently replace the other in `LOGGING`.
    """

    with pytest.raises(ValidationError, match="clash with generated handler names"):
        build(tmp_path, log_handlers={name: {"class": "logging.StreamHandler"}})


def test_logging_without_files_needs_no_logs_root(tmp_path: pathlib.Path) -> None:
    """
    `logs_root` is there for files; console- or Sentry-only logging is not.

    An absolute file has a place of its own, and needs no root either.
    """

    config = build(
        log_handlers={"console": {"class": "logging.StreamHandler"}},
        log_files={"myapp": ["console", str(tmp_path / "app.log")]},
        root_log_file="console",
    )["LOGGING"]

    assert config["root"]["handlers"] == ["console"]
    assert config["handlers"][f"file:{(tmp_path / 'app.log').as_posix()}"]["filename"] == tmp_path / "app.log"


def test_a_relative_file_needs_logs_root() -> None:
    """
    Relative to what would otherwise be the working directory of whoever
    started the process — a different place under systemd, a container and
    a shell.
    """

    with pytest.raises(ValidationError, match=r"app\.log: a relative log file needs logs_root"):
        build(log_files={"myapp": "app.log"})
