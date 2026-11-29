"""
`AlterPydantic`'s own surface, and the ways it refuses to run.
"""

from typing import Any

import pytest
from django.db import connection
from django_test_migrations.migrator import Migrator

from pined.django.db.migrations import AlterPydantic, F, R
from pined.django.db.pydantic_field.migrations import _process_database
from pined.django.db.pydantic_field.schema import SchemaManager
from tests.testapp.models import Terminal
from tests.testapp.schemas import Metadata


def test_the_operation_describes_itself() -> None:
    """
    What `makemigrations` and `migrate` read off the operation.

    The model name is normalised on the way in, since everything
    downstream — the schema file's name included — is keyed by the
    lower-cased one.
    """

    operation = AlterPydantic("Terminal", "metadata", "abc")

    assert operation.model_name == "terminal"
    assert operation.describe() == "Revalidate data in terminal.metadata"
    assert operation.migration_name_fragment == "revalidate_terminal_metadata"
    assert AlterPydantic.__module__ == "pined.django.db.migrations"
    assert (AlterPydantic.reversible, AlterPydantic.reduces_to_sql, AlterPydantic.atomic) == (True, False, True)


def test_deconstruct_keeps_what_was_set_and_nothing_else() -> None:
    """
    Empty optionals stay out of the generated migration.
    """

    def transform(data: Any) -> Any:
        return data

    bare = AlterPydantic("Terminal", "metadata", "abc").deconstruct()

    assert bare == ("AlterPydantic", [], {"model_name": "terminal", "name": "metadata", "schema_hash": "abc"})

    _, _, kwargs = AlterPydantic(
        "Terminal",
        "metadata",
        "abc",
        previous_schema_hash="def",
        forwards_defaults={"a": F("b")},
        backwards_defaults={"c": R("d")},
        forwards_transform=transform,
        override_fields="*",
    ).deconstruct()

    assert kwargs["previous_schema_hash"] == "def"
    assert kwargs["forwards_defaults"]["a"].field_name == "b"
    assert kwargs["backwards_defaults"]["c"].old_name == "d"
    assert kwargs["forwards_transform"] is transform
    assert kwargs["override_fields"] == "*"
    assert "backwards_transform" not in kwargs


def test_a_row_that_cannot_validate_names_itself(migrator: Migrator, write_raw: Any) -> None:
    """
    An unvalidatable row fails the migration, pointing at its own pk.
    """

    state = migrator.apply_initial_migration(("testapp", "0002_metadata_defaults"))
    model = state.apps.get_model("testapp", "Terminal")
    pk = model.objects.create().pk
    write_raw(
        "testapp_terminal",
        pk,
        {"os_version": "13", "update_attempts": "not-an-int", "max_backup": 20, "region": "eu"},
    )

    with pytest.raises(RuntimeError, match=rf"Failed to migrate Terminal\(pk={pk}\)\.metadata"):
        migrator.apply_tested_migration(("testapp", "0003_metadata_expressions"))

    # The row would fail again on the way the migrator unwinds itself.
    write_raw("testapp_terminal", pk, None)


def test_a_plain_json_field_is_refused(migrator: Migrator) -> None:
    """
    Nothing stops you pointing the operation at any field — this does.
    """

    state = migrator.apply_initial_migration(("testapp", "0005_metadata_transform"))
    operation = AlterPydantic("Terminal", "extra", "unused")

    with (
        connection.schema_editor() as editor,
        pytest.raises(TypeError, match=r"Terminal\.extra is not a PydanticField"),
    ):
        operation.database_process("testapp", editor, state, "unused", {}, None)


@pytest.fixture
def rebuilds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """
    The hashes `SchemaManager.get_model` is asked to rebuild, none of which
    it actually does.
    """

    asked: list[str] = []

    def get_model(_self: SchemaManager, model_hash: str, _title: str) -> Any:
        asked.append(model_hash)
        return Metadata

    monkeypatch.setattr(SchemaManager, "get_model", get_model)
    return asked


@pytest.mark.django_db
def test_a_table_with_no_values_is_never_rebuilt(rebuilds: list[str]) -> None:
    """
    No row holds a value, so there is nothing to resolve a model for.

    Which is how a field over a schema that cannot be rebuilt still gets
    created, along with its table.
    """

    Terminal.objects.create(metadata=None)
    _process_database(Terminal, Terminal._meta.get_field("metadata"), "historical", connection, {}, None)

    assert rebuilds == []


@pytest.mark.django_db
def test_the_current_shape_is_validated_by_the_model_itself(rebuilds: list[str], read_raw: Any) -> None:
    """
    A schema the class still hashes to is the class, so nothing is rebuilt.
    """

    pk = Terminal.objects.create(metadata=Metadata()).pk
    field = Terminal._meta.get_field("metadata")
    _process_database(Terminal, field, field.current_schema, connection, {"region": "eu"}, None)

    assert rebuilds == []
    assert read_raw("testapp_terminal", pk)["region"] == "eu"


@pytest.mark.django_db
def test_a_historical_shape_is_rebuilt(rebuilds: list[str]) -> None:
    """
    Any other schema is a shape the class no longer has.
    """

    Terminal.objects.create(metadata=Metadata())
    _process_database(Terminal, Terminal._meta.get_field("metadata"), "historical", connection, {}, None)

    assert rebuilds == ["historical"]
