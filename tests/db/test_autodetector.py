"""
`PydanticFieldGenerator` — the part that notices a schema changed.

Django's own `MigrationAutodetector` is what runs: the
`pined.django.autodetector` app wraps it with the registered generators when
it is ready.

Everything here runs on hand-built states with a dry-run questioner, so no
database is touched and no schema file is written.
"""

import pathlib
from typing import Any

import pytest
from django.db import models
from django.db.migrations import AddField, CreateModel
from django.db.migrations.autodetector import MigrationAutodetector
from django.db.migrations.graph import MigrationGraph
from django.db.migrations.questioner import NonInteractiveMigrationQuestioner
from django.db.migrations.state import ModelState, ProjectState

from pined.django.autodetector import FieldContext
from pined.django.db.migrations import AlterPydantic
from pined.django.db.models import PydanticField
from pined.django.db.pydantic_field.migrations import PydanticFieldGenerator
from pined.django.db.pydantic_field.schema import SchemaManager
from tests.testapp.schemas import Metadata

CURRENT_HASH, _ = SchemaManager.generate_model_hash(Metadata)


def project(spec: dict[str, Any] | None) -> ProjectState:
    """
    A project holding one `Terminal`, or nothing at all.

    Args:
        spec: `with_field` and `schema_hash` for the model's state, or
            `None` for a project that has no models yet.
    """

    if spec is None:
        return ProjectState()

    fields: list[tuple[str, models.Field]] = [("id", models.AutoField(primary_key=True))]
    if spec.get("with_field", True):
        field = PydanticField(Metadata, null=True, default=None)
        field._schema_hash = spec.get("schema_hash")
        fields.append(("metadata", field))

    state = ProjectState()
    state.add_model(ModelState("otherapp", "Terminal", fields))
    return state


@pytest.mark.parametrize(
    ("before", "after", "questioner_kwargs", "expected"),
    [
        pytest.param(
            None,
            {},
            {},
            [(CreateModel, None, None), (AlterPydantic, CURRENT_HASH, None)],
            id="a-new-model-records-its-schema",
        ),
        pytest.param(
            {"schema_hash": "stale"},
            {"schema_hash": "stale"},
            {},
            [(AlterPydantic, CURRENT_HASH, "stale")],
            id="a-moved-hash-is-migrated-from-the-old-one",
        ),
        pytest.param(
            {"schema_hash": CURRENT_HASH},
            {"schema_hash": CURRENT_HASH},
            {},
            [],
            id="an-unchanged-hash-generates-nothing",
        ),
        pytest.param(
            {"with_field": False},
            {},
            {},
            [(AddField, None, None), (AlterPydantic, CURRENT_HASH, None)],
            id="a-field-added-later-has-no-previous-schema",
        ),
        pytest.param(
            {"schema_hash": "stale"},
            {"schema_hash": "stale"},
            {"specified_apps": {"someapp"}},
            [],
            id="another-app-named-leaves-this-one-alone",
        ),
    ],
)
def test_what_the_autodetector_notices(
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
    questioner_kwargs: dict[str, Any],
    expected: list[tuple[type, str | None, str | None]],
) -> None:
    """
    The operations generated, in order, with the hashes they carry.

    The order is the assertion the first case is about: an `AlterPydantic`
    has to land after the `CreateModel` that brought the field in.
    """

    questioner = NonInteractiveMigrationQuestioner(dry_run=True, **questioner_kwargs)
    detector = MigrationAutodetector(project(before), project(after), questioner)

    changes = detector._detect_changes()
    operations = [operation for migration in changes.get("otherapp", []) for operation in migration.operations]

    assert [
        (type(operation), getattr(operation, "schema_hash", None), getattr(operation, "previous_schema_hash", None))
        for operation in operations
    ] == expected


def test_defaults_are_not_asked_for_without_anyone_to_ask() -> None:
    """
    Outside an interactive run there is nobody to answer the prompts.
    """

    detector = MigrationAutodetector(ProjectState(), ProjectState(), NonInteractiveMigrationQuestioner(dry_run=True))
    context = FieldContext(detector, "otherapp", "terminal", "metadata", "terminal", "metadata")

    assert PydanticFieldGenerator._ask_defaults(context, Metadata) == {}


def test_a_real_run_records_the_schema(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    """
    Off dry-run, the schema is written next to the app's migrations.
    """

    monkeypatch.setattr(SchemaManager, "basedir", property(lambda _self: tmp_path))
    questioner = NonInteractiveMigrationQuestioner(dry_run=False)
    detector = MigrationAutodetector(ProjectState(), project({}), questioner)

    detector._detect_changes()

    assert SchemaManager("otherapp").version_exists(CURRENT_HASH)
    assert (tmp_path / "_pydantic_schemas.json").exists()


def test_a_renamed_field_migrates_from_the_schema_it_had(
    monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path
) -> None:
    """
    A rename is no new field: the rows keep the schema they had. The
    schema file is the app's, so nothing in it has to follow the name.
    """

    monkeypatch.setattr(SchemaManager, "basedir", property(lambda _self: tmp_path))

    before = project({"schema_hash": "stale"})
    after = ProjectState()
    field = PydanticField(Metadata, null=True, default=None)
    after.add_model(ModelState("otherapp", "Terminal", [("id", models.AutoField(primary_key=True)), ("meta", field)]))
    questioner = NonInteractiveMigrationQuestioner(defaults={"ask_rename": True}, dry_run=False)

    changes = MigrationAutodetector(before, after, questioner)._detect_changes()
    operations = [operation for migration in changes["otherapp"] for operation in migration.operations]

    assert [type(operation).__name__ for operation in operations] == ["RenameField", "AlterPydantic"]
    assert (operations[1].name, operations[1].previous_schema_hash) == ("meta", "stale")


def test_migrate_asking_for_changes_writes_nothing(monkeypatch: pytest.MonkeyPatch, tmp_path: pathlib.Path) -> None:
    """
    `migrate` builds an autodetector with no questioner of its own, which
    leaves `dry_run` unset. That is no permission to write.
    """

    monkeypatch.setattr(SchemaManager, "basedir", property(lambda _self: tmp_path))

    MigrationAutodetector(ProjectState(), project({})).changes(graph=MigrationGraph())

    assert list(tmp_path.iterdir()) == []
