import enum
import logging
from collections.abc import Callable, Sequence
from typing import Any, NoReturn, override


class _Missing(enum.Enum):
    """
    Marks a path that gave out, apart from a `None` that is really there.
    """

    MISSING = enum.auto()


_MISSING = _Missing.MISSING

logger = logging.getLogger("pined.django.dig")


class Dig:
    """
    A path into a payload, written as plain attribute and item access.

    Each step reads a dict by key, a sequence by index and anything else by
    attribute, so one path crosses all three without a line of `if` and
    `try` per level. A step that does not resolve — a key nobody put there,
    an index past the end, an attribute the object does not carry — leaves
    the `Dig` empty, every later step keeps it so, and `out` hands back
    the default.

    `.name` and `["name"]` take the same step. The item form reaches what
    the attribute form cannot: a key named like a method of `Dig` itself
    (`into`, `map`, `out`), or one starting and ending with `__`. An index
    may be written as a string, since that is how one arrives from a dotted
    path. Strings and bytes are never indexed: a path that reaches one by
    mistake would otherwise go on to a single character.

    Examples:
        ```
        Dig(payload).data.items[0].name.out("")
        Dig(payload).data.tags.map(", ".join).out()
        Dig(payload).into(*"data.items.0.name".split(".")).out()
        ```
    """

    __slots__ = ("__value",)

    def __init__(self, value: Any) -> None:
        """
        Start a path at `value`.

        Args:
            value: What the first step is taken against.
        """

        self.__value = value

    def __getattr__(self, name: str) -> "Dig":
        """
        Takes `name` as the next step.

        Reached only for names `Dig` itself does not carry. Dunders are
        refused, since `copy`, `pickle` and friends look them up to learn
        what an object supports, and a `Dig` answer would mislead them.

        Args:
            name: The step.

        Returns:
            The `Dig` one step further.

        Raises:
            AttributeError: For a dunder, or before `__init__` has run.
        """

        if (name.startswith("__") and name.endswith("__")) or name == "_Dig__value":
            raise AttributeError(name)
        return self.into(name)

    def __getitem__(self, step: int | str) -> "Dig":
        """
        Takes `step` as the next step.

        Args:
            step: A key, an index or an attribute name.

        Returns:
            The `Dig` one step further.
        """

        return self.into(step)

    def into(self, *path: int | str) -> "Dig":
        """
        Takes every step of `path` in turn.

        For a path that is built rather than written. The default belongs
        to `out`: a second argument here is a second step, not a
        fallback as in `dict.get`.

        Args:
            *path: The steps, in order.

        Returns:
            The `Dig` at the end of `path`.
        """

        value = self.__value
        for step in path:
            if value is _MISSING:
                break
            value = _step(value, step)
        return Dig(value)

    def map(self, func: Callable[[Any], Any]) -> "Dig":
        """
        Applies `func` to the value reached so far.

        Skipped on an empty `Dig`. A call that raises empties it, the same
        as a step that does not resolve, and the exception goes to the
        `pined.django.dig` logger as a warning.

        Args:
            func: Takes the value, returns the next one.

        Returns:
            A `Dig` of what `func` returned.
        """

        if self.__value is _MISSING:
            return self
        try:
            return Dig(func(self.__value))
        # The call is the caller's, and so is whatever it raises: it gives
        # out the same way a missing key does. Unlike a missing key, it may
        # be a bug, so it is logged rather than lost. The value stays out of
        # the message: a payload may carry what a log should not.
        except Exception:
            logger.warning("Dig.map: %r raised", func, exc_info=True)
            return Dig(_MISSING)

    def out(self, default: Any = None) -> Any:
        """
        Ends the path.

        Args:
            default: Handed back when a step did not resolve.

        Returns:
            The value the path reached, or `default`.
        """

        return default if self.__value is _MISSING else self.__value

    def __iter__(self) -> NoReturn:
        """
        Refuses to iterate.

        Without it, `__getitem__` makes a `Dig` iterable the old way, by
        index until `IndexError` — which an empty `Dig` never raises.

        Raises:
            TypeError: Always.
        """

        raise TypeError("Dig is not iterable; dig it out first")

    def __contains__(self, item: object) -> NoReturn:
        """
        Refuses a membership test, for the same reason as `__iter__`.

        Args:
            item: Unused.

        Raises:
            TypeError: Always.
        """

        raise TypeError("Dig does not support `in`; dig it out first")

    @override
    def __repr__(self) -> str:
        """
        Shows the value, or that there is none.
        """

        return "Dig(<missing>)" if self.__value is _MISSING else f"Dig({self.__value!r})"


def _step(value: Any, step: Any) -> Any:
    """
    Takes one step from `value`.

    Args:
        value: The value reached so far.
        step: A key, an index or an attribute name.

    Returns:
        The value one step further, or `_MISSING`.
    """

    if isinstance(value, dict):
        try:
            return value[step]
        except (KeyError, TypeError):
            return _MISSING

    if _is_indexable(value) and (index := _as_index(step)) is not None:
        try:
            return value[index]
        except IndexError:
            return _MISSING

    # A sequence the step does not index still has attributes: a named
    # tuple's fields are read here.
    if isinstance(step, str):
        return getattr(value, step, _MISSING)
    return _MISSING


def _is_indexable(value: Any) -> bool:
    """
    Tells whether `value` is a sequence a step may index.

    Args:
        value: The value reached so far.

    Returns:
        `True` for a sequence that is neither text nor bytes.
    """

    return isinstance(value, Sequence) and not isinstance(value, str | bytes | bytearray)


def _as_index(step: Any) -> int | None:
    """
    Reads `step` as a sequence index.

    Args:
        step: A path step.

    Returns:
        The index, or `None` when `step` is not an `int` or a string of one.
    """

    if isinstance(step, int):
        return step
    if isinstance(step, str):
        try:
            return int(step)
        except ValueError:
            return None
    return None
