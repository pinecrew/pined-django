"""
`SchemaManager`, and a guard on the hashes the test app has committed.
"""

import importlib
import itertools
import json
import pathlib
from typing import Annotated, Any, Literal

import pydantic
import pytest
from django.core.management import call_command
from json_schema_to_pydantic import create_model

from pined.django.db.pydantic_field.migrations import AlterPydantic
from pined.django.db.pydantic_field.schema import SchemaManager
from tests.testapp.schema_history import VERSIONS

MIGRATIONS = (
    "0001_initial",
    "0002_metadata_defaults",
    "0003_metadata_expressions",
    "0004_metadata_override",
    "0005_metadata_transform",
    "0006_device_metadata",
    "0007_device_revalidate",
)


class Shape(pydantic.BaseModel):
    """
    A model to hash and rebuild.
    """

    required: str
    optional: int = 3


def twin(name: str = "Shape", doc: str | None = None) -> type[pydantic.BaseModel]:
    """
    Build `Shape` again from the outside, under a name and doc of choice.
    """

    return pydantic.create_model(
        name,
        __doc__=Shape.__doc__ if doc is None else doc,
        required=(str, ...),
        optional=(int, 3),
    )


@pytest.fixture
def manager(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> SchemaManager:
    """
    A manager writing into `tmp_path` instead of an app's migrations.
    """

    monkeypatch.setattr(SchemaManager, "basedir", property(lambda _self: tmp_path))
    return SchemaManager("testapp")


def test_a_look_writes_nothing(manager: SchemaManager, tmp_path: pathlib.Path) -> None:
    """
    An app with no versions yet has none, and still no file.
    """

    assert manager.file == tmp_path / "_pydantic_schemas.json"
    assert manager.versions == {}
    assert list(tmp_path.iterdir()) == []


@pytest.mark.usefixtures("manager")
def test_the_legacy_files_are_read_and_carried_over(tmp_path: pathlib.Path) -> None:
    """
    A file per model and field, as earlier releases wrote, is still read,
    and the first version saved takes its content into the app's file.
    """

    (tmp_path / "_schema_terminal__metadata.json").write_text('{"old": {"type": "object"}}')
    (tmp_path / "_schema_device__metadata.json").write_text('{"older": {"type": "array"}}')

    loaded = SchemaManager("testapp")
    loaded.save_version(Shape)

    assert {"old", "older"} <= set(loaded.versions)
    assert {"old", "older"} <= set(json.loads(loaded.file.read_text()))


def test_a_new_app_gets_its_directory(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    """
    Saving into an app with no migrations directory yet creates it.
    """

    monkeypatch.setattr(SchemaManager, "basedir", property(lambda _self: tmp_path / "migrations"))

    SchemaManager("testapp").save_version(Shape)

    assert (tmp_path / "migrations" / "_pydantic_schemas.json").exists()


def test_a_version_is_saved_once(manager: SchemaManager) -> None:
    """
    A saved version is found by its hash, and not written again.
    """

    model_hash, _ = SchemaManager.generate_model_hash(Shape)
    manager.save_version(Shape)
    saved = manager.file.read_text()

    assert manager.version_exists(model_hash)
    assert SchemaManager("testapp").version_exists(model_hash)

    manager.ensure_version(model_hash, Shape)

    assert manager.file.read_text() == saved


def test_the_hash_covers_the_shape_and_nothing_else() -> None:
    """
    The same shape hashes the same, however named and however documented.

    Where exactly the fingerprint draws that line is
    `test_fingerprint.py`'s subject; this is the one promise
    `generate_model_hash` itself makes.
    """

    original, _ = SchemaManager.generate_model_hash(Shape)

    assert SchemaManager.generate_model_hash(twin())[0] == original
    assert SchemaManager.generate_model_hash(twin(name="Renamed", doc="Something else."))[0] == original


def test_what_lands_on_disk(manager: SchemaManager) -> None:
    """
    The stored schema is the normalized one, documentation and all gone.

    Nothing reads the file but `get_model`, and a data migration has no
    use for a docstring — so it is not written. `required` arrives sorted
    for the same reason it is sorted before hashing.
    """

    manager.save_version(Shape)
    stored = next(iter(manager.versions.values()))

    assert stored == {
        "properties": {"optional": {"default": 3, "type": "integer"}, "required": {"type": "string"}},
        "required": ["required"],
        "type": "object",
    }


def test_get_model_rebuilds_the_shape(manager: SchemaManager) -> None:
    """
    A recorded schema comes back as a working model, named after the field.

    The name is handed back by `get_model`, since the schema no longer
    carries one — without it a row that fails to validate would be
    reported against an anonymous `DynamicModel`.
    """

    model_hash, _ = SchemaManager.generate_model_hash(Shape)
    manager.save_version(Shape)

    rebuilt = manager.get_model(model_hash, "terminal.metadata")

    assert set(rebuilt.model_fields) == {"required", "optional"}
    assert rebuilt.model_fields["required"].is_required()
    assert rebuilt(required="x").optional == 3
    assert rebuilt.__name__ == "terminal.metadata"


def test_get_model_rebuilds_a_union_root_as_a_union(manager: SchemaManager) -> None:
    """
    A `RootModel` over a union comes back as the union of its arms.

    There is no model to call `model_validate` on, which is why a row is
    validated through an adapter.
    """

    class Cat(pydantic.BaseModel):
        kind: Literal["cat"] = "cat"

    class Dog(pydantic.BaseModel):
        kind: Literal["dog"] = "dog"

    class Pet(pydantic.RootModel[Annotated[Cat | Dog, pydantic.Field(discriminator="kind")]]):
        pass

    model_hash, _ = SchemaManager.generate_model_hash(Pet)
    manager.save_version(Pet)

    rebuilt = manager.get_model(model_hash, "terminal.metadata")

    assert not hasattr(rebuilt, "model_validate")
    assert pydantic.TypeAdapter(rebuilt).validate_python({"kind": "dog"}).kind == "dog"


class Node(pydantic.BaseModel):
    """
    Refers to itself through an `anyOf`.
    """

    name: str = ""
    child: "Node | None" = None


class Tree(pydantic.BaseModel):
    """
    Refers to itself through a list.
    """

    kids: "list[Tree]" = []


# lazy: names the two models below before they exist
type Step = Annotated[Row | Loop, pydantic.Field(discriminator="kind")]


class Row(pydantic.BaseModel):
    """
    A leaf of the step tree.
    """

    kind: Literal["row"] = "row"
    line: int = 0


class Loop(pydantic.BaseModel):
    """
    Refers back to a union of steps, through a `type` alias.
    """

    kind: Literal["loop"] = "loop"
    children: list[Step] = []


class Body(pydantic.BaseModel):
    """
    A tree of steps.
    """

    steps: list[Step] = []


@pytest.mark.parametrize(
    ("model", "data"),
    [
        pytest.param(Node, {"child": {"child": {"name": "deep"}}}, id="through-an-anyOf"),
        pytest.param(Tree, {"kids": [{"kids": [{}]}]}, id="through-a-list"),
        pytest.param(
            Body,
            {"steps": [{"kind": "loop", "children": [{"kind": "loop", "children": [{"kind": "row", "line": 3}]}]}]},
            id="through-a-union-alias",
        ),
    ],
)
def test_get_model_rebuilds_a_recursive_shape(
    manager: SchemaManager, model: type[pydantic.BaseModel], data: dict[str, Any]
) -> None:
    """
    A model referring to itself comes back whole, however it does so.

    The library alone fails on the first and the last: see
    `pined.django.db.pydantic_field.builder`.
    """

    model_hash, _ = SchemaManager.generate_model_hash(model)
    manager.save_version(model)

    rebuilt = pydantic.TypeAdapter(manager.get_model(model_hash, "terminal.metadata"))

    assert rebuilt.dump_python(rebuilt.validate_python(data)) == model.model_validate(data).model_dump()


def test_the_builder_leaves_a_plain_shape_as_the_library_builds_it(manager: SchemaManager) -> None:
    """
    Only recursion is handled differently; anything else comes out the same.
    """

    model_hash, schema = SchemaManager.generate_model_hash(Shape)
    manager.save_version(Shape)
    titled = {"title": "terminal.metadata", **schema}

    assert (
        manager.get_model(model_hash, "terminal.metadata").model_json_schema()
        == create_model(titled).model_json_schema()
    )


def alter_operations() -> list[AlterPydantic]:
    """
    Every `AlterPydantic` the test app's migrations declare.
    """

    return [
        operation
        for name in MIGRATIONS
        for operation in importlib.import_module(f"tests.testapp.migrations.{name}").Migration.operations
        if isinstance(operation, AlterPydantic)
    ]


def committed_schemas() -> dict[str, Any]:
    """
    Every schema the test app has on disk, by hash.
    """

    basedir = pathlib.Path(__file__).parents[1] / "testapp" / "migrations"
    return json.loads((basedir / SchemaManager.FILE_NAME).read_text())


def test_the_committed_chain_agrees_with_the_history() -> None:
    """
    Every hash a migration names is on disk, and stands for a known shape.

    This is the test that catches a pydantic release changing
    `model_json_schema()`: regenerate the schema files and the hashes in
    the migrations rather than chasing a `KeyError` out of a data
    migration.
    """

    stored = committed_schemas()
    operations = alter_operations()
    hashes = [SchemaManager.generate_model_hash(version)[0] for version in VERSIONS]

    declared = {
        model_hash
        for operation in operations
        for model_hash in (operation.schema_hash, operation.previous_schema_hash)
        if model_hash is not None
    }
    assert declared <= set(stored)

    assert [
        version.__name__ for version in VERSIONS if SchemaManager.generate_model_hash(version)[0] not in stored
    ] == []

    steps = [
        (operation.previous_schema_hash, operation.schema_hash)
        for operation in operations
        if operation.model_name == "terminal"
    ]
    assert steps == [(None, hashes[0]), *itertools.pairwise(hashes)]


@pytest.mark.django_db
def test_the_models_agree_with_the_last_migration() -> None:
    """
    `makemigrations` finds nothing left to generate.
    """

    call_command("makemigrations", "testapp", "--check", "--dry-run", verbosity=0)
