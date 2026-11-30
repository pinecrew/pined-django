"""
`Logger` — `funcName` as `module.Class.method`, not a bare name.
"""

import logging
from collections.abc import Callable
from logging.handlers import BufferingHandler

import pytest

import pined.django.logging
from pined.django.logging import Logger


class Service:
    """
    Something whose method logs, so the class shows in the name.
    """

    def run(self, logger: logging.Logger) -> None:
        """
        Logs from a method.
        """

        logger.info("ran")


def standalone(logger: logging.Logger) -> None:
    """
    Logs from a module-level function.
    """

    logger.info("ran")


def relay(logger: logging.Logger) -> None:
    """
    Logs on behalf of whoever called it.
    """

    logger.info("relayed", stacklevel=2)


@pytest.fixture
def buffer() -> BufferingHandler:
    """
    Keeps every record it is handed.
    """

    return BufferingHandler(capacity=16)


@pytest.fixture
def logger(buffer: BufferingHandler) -> Logger:
    """
    A `Logger` of its own, outside the manager, writing into `buffer`.
    """

    logger = Logger(__name__)
    logger.addHandler(buffer)
    return logger


@pytest.mark.parametrize(
    ("call", "qualname"),
    [
        pytest.param(Service().run, "Service.run", id="a-method"),
        pytest.param(standalone, "standalone", id="a-function"),
    ],
)
def test_the_caller_is_named_in_full(
    call: Callable[[logging.Logger], None],
    qualname: str,
    logger: Logger,
    buffer: BufferingHandler,
) -> None:
    """
    The module and the qualified name, where the stock logger says `run`.
    """

    call(logger)

    assert buffer.buffer[-1].funcName == f"{__name__}.{qualname}"


def test_a_nested_function_keeps_its_locals(logger: Logger, buffer: BufferingHandler) -> None:
    """
    `co_qualname` as it is, `<locals>` included.
    """

    def inner() -> None:
        logger.info("ran")

    inner()

    expected = f"{__name__}.test_a_nested_function_keeps_its_locals.<locals>.inner"
    assert buffer.buffer[-1].funcName == expected


def test_stacklevel_still_counts_from_the_caller(logger: Logger, buffer: BufferingHandler) -> None:
    """
    The override adds its own frame; the caller's `stacklevel` stays theirs.
    """

    relay(logger)

    assert buffer.buffer[-1].funcName == f"{__name__}.test_stacklevel_still_counts_from_the_caller"


def test_a_caller_without_a_module_keeps_its_qualname(logger: Logger, buffer: BufferingHandler) -> None:
    """
    Code run through `exec` with bare globals has no `__name__` to prepend.
    """

    exec(compile("def caller():\n    logger.info('ran')\n\ncaller()\n", "<snippet>", "exec"), {"logger": logger})

    assert buffer.buffer[-1].funcName == "caller"


def test_without_frames_the_stock_name_stays(
    logger: Logger,
    buffer: BufferingHandler,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    An interpreter that gives no frames gets the bare name `logging` found.
    """

    monkeypatch.setattr(pined.django.logging, "currentframe", lambda: None)

    standalone(logger)

    assert buffer.buffer[-1].funcName == "standalone"
