"""
`Wrap` — one path over dicts, sequences and objects.
"""

import copy
import dataclasses
import logging
import pickle
from typing import Any, NamedTuple

import pytest

from pined.django.utils.nested import Wrap


@dataclasses.dataclass
class Node:
    """
    Something reached by attribute rather than by key.
    """

    name: str = "leaf"


class Point(NamedTuple):
    """
    A sequence whose fields are read by attribute too.
    """

    x: int
    y: int


PAYLOAD = {"data": {"items": [{"name": "first"}, {"name": "second"}], "node": Node(), "tags": ["a", "b"]}}


@pytest.mark.parametrize(
    ("obj", "path", "expected"),
    [
        pytest.param({"a": 1}, ("a",), 1, id="dict-key"),
        pytest.param({"a": 1}, ("missing",), None, id="missing-key"),
        pytest.param({"a": 1}, ("a", "deeper"), None, id="through-a-scalar"),
        pytest.param(["first"], ("0",), "first", id="list-index-as-a-string"),
        pytest.param(["first"], (0,), "first", id="list-index-as-a-number"),
        pytest.param(["first"], ("7",), None, id="index-out-of-range"),
        pytest.param(["first"], ("nope",), None, id="index-that-is-not-a-number"),
        pytest.param({"a": 1}, (0,), None, id="an-index-into-a-dict"),
        pytest.param(object(), (0,), None, id="a-path-step-that-fits-nothing"),
        pytest.param((1, 2), (0,), 1, id="tuple-index"),
        pytest.param((1, 2), ("1",), 2, id="tuple-index-as-a-string"),
        pytest.param(Point(1, 2), ("y",), 2, id="named-tuple-field"),
        pytest.param(Point(1, 2), (0,), 1, id="named-tuple-index"),
        pytest.param("abc", (0,), None, id="a-string-is-not-indexed"),
        pytest.param(b"abc", (0,), None, id="bytes-are-not-indexed"),
        pytest.param(Node(), ("name",), "leaf", id="an-attribute"),
        pytest.param(Node(), ("nothing",), None, id="an-attribute-nobody-carries"),
        pytest.param({"items": 1}, ("items",), 1, id="a-key-before-a-dict-method"),
        pytest.param({"a": None}, ("a",), None, id="a-none-that-is-there"),
        pytest.param(["first"], ((1, 2),), None, id="a-step-that-is-neither-index-nor-name"),
        pytest.param(["first"], (None,), None, id="a-none-step"),
        # The whole point: three kinds of step in one path.
        pytest.param(PAYLOAD, ("data", "items", 1, "name"), "second", id="dict-list-dict"),
        pytest.param(PAYLOAD, ("data", "node", "name"), "leaf", id="dict-object"),
        pytest.param(PAYLOAD, ("data", "items", "0", "name"), "first", id="the-index-written-as-a-string"),
    ],
)
def test_what_a_path_reaches(obj: Any, path: tuple[Any, ...], expected: Any) -> None:
    """
    Each kind of step, and the ones that give out.
    """

    assert Wrap(obj).get(*path).unwrap() == expected


def test_attribute_and_item_access_take_the_same_steps() -> None:
    """
    The written path and the built one end in the same place.
    """

    assert Wrap(PAYLOAD).data.items[1].name.unwrap() == "second"
    assert Wrap(PAYLOAD)["data"]["items"]["1"]["name"].unwrap() == "second"
    assert Wrap(PAYLOAD).data.node.name.unwrap() == "leaf"


@pytest.mark.parametrize(
    ("obj", "path"),
    [
        pytest.param({"a": 1}, ("missing",), id="a-key-nobody-put-there"),
        pytest.param(["first"], ("7",), id="past-the-end"),
        pytest.param(Node(), ("nothing",), id="an-attribute-nobody-carries"),
        pytest.param(PAYLOAD, ("data", "items", 9, "name"), id="halfway-along"),
    ],
)
def test_default_comes_back_wherever_it_gives_out(obj: Any, path: tuple[Any, ...]) -> None:
    """
    `default` is the answer once a step does not resolve.

    Including partway along a longer path — the steps that follow do not
    start again from `None`.
    """

    sentinel = object()

    assert Wrap(obj).get(*path).unwrap(sentinel) is sentinel


def test_a_none_that_is_there_is_not_the_default() -> None:
    """
    Only a step that gave out falls back to `default`.
    """

    assert Wrap({"a": None}).a.unwrap("default") is None


def test_an_empty_path_is_the_object_itself() -> None:
    """
    Nothing to walk, nothing to give out.
    """

    assert Wrap(PAYLOAD).get().unwrap() is PAYLOAD
    assert Wrap(None).unwrap("unused") is None


def test_names_wrap_carries_are_reached_by_item() -> None:
    """
    A key named like a method of `Wrap` needs the item form.
    """

    payload = {"get": 1, "map": 2, "unwrap": 3, "__init__": 4}

    assert [Wrap(payload)[key].unwrap() for key in payload] == [1, 2, 3, 4]


def test_a_single_underscore_is_a_step_and_a_dunder_is_not() -> None:
    """
    `_id` is a payload's; `__deepcopy__` is a question `copy` asks.
    """

    assert Wrap({"_id": 1})._id.unwrap() == 1
    with pytest.raises(AttributeError):
        Wrap({"__deepcopy__": 1}).__deepcopy__  # noqa: B018


def test_map_transforms_the_value() -> None:
    """
    The path carries on from what the call returns.
    """

    assert Wrap(PAYLOAD).data.tags.map(", ".join).unwrap() == "a, b"
    assert Wrap(Node()).name.map(str.upper).unwrap() == "LEAF"
    assert Wrap({"a": [1, 2, 3]}).a.map(lambda xs: [x * 2 for x in xs])[1].unwrap() == 4


def test_map_that_raises_gives_out(caplog: pytest.LogCaptureFixture) -> None:
    """
    `default` comes back, not the value the call was handed.

    The exception is logged, with its traceback, but without the value.
    """

    with caplog.at_level(logging.WARNING, logger="pined.django.wrap"):
        assert Wrap({"a": "secret"}).a.map(int).unwrap("default") == "default"
        assert Wrap({"a": "x"}).a.map(int).real.unwrap("default") == "default"

    first = caplog.records[0]
    assert first.name == "pined.django.wrap"
    assert first.exc_info is not None
    assert isinstance(first.exc_info[1], ValueError)
    assert "secret" not in first.getMessage()


def test_map_is_skipped_once_the_path_gave_out() -> None:
    """
    `func` is never handed the marker for a missing value.
    """

    calls = []

    assert Wrap({}).missing.map(calls.append).unwrap("default") == "default"
    assert calls == []


@pytest.mark.parametrize(
    "use",
    [
        pytest.param(list, id="iter"),
        pytest.param(lambda wrap: "a" in wrap, id="contains"),
    ],
)
def test_a_wrap_is_not_iterable(use: Any) -> None:
    """
    Iteration and `in` are refused.

    An empty `Wrap` never raises `IndexError`, so iterating one by index
    would never end.
    """

    with pytest.raises(TypeError):
        use(Wrap({}).missing)


def test_copy_and_pickle_see_a_plain_object() -> None:
    """
    Their dunder lookups are not taken for path steps.
    """

    wrap = Wrap({"a": [1]})

    assert copy.deepcopy(wrap).a[0].unwrap() == 1
    assert pickle.loads(pickle.dumps(wrap)).a[0].unwrap() == 1


def test_repr_tells_a_value_from_a_missing_one() -> None:
    """
    For whoever prints one while debugging.
    """

    assert repr(Wrap([1])) == "Wrap([1])"
    assert repr(Wrap({}).missing) == "Wrap(<missing>)"
