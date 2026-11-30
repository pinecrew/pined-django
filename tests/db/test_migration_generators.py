"""
`pined.django.autodetector` — generators registered per field type.

A field type of its own and a generator that records what it was asked
stand in for `PydanticField`, so what is under test is the dispatch and the
placement, not any one generator.
"""

from __future__ import annotations

import inspect
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast, override

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.db import models
from django.db.migrations import (
    AddField,
    AlterField,
    CreateModel,
    DeleteModel,
    RemoveField,
    RenameField,
    RenameModel,
)
from django.db.migrations.autodetector import MigrationAutodetector, OperationDependency
from django.db.migrations.operations.base import Operation
from django.db.migrations.questioner import MigrationQuestioner
from django.db.migrations.state import ModelState, ProjectState
from django.test import override_settings
from django.test.utils import isolate_apps

from pined.django.autodetector import FieldContext, MigrationGenerator, generators
from tests import conf

if TYPE_CHECKING:
    from collections.abc import Iterable


class TaggedField(models.JSONField):
    """
    A field type that wants a generator.
    """

    requires_migration_generator = True


class SubTaggedField(TaggedField):
    """
    Served by its parent's generator unless it has one of its own.
    """


class Marker(Operation):
    """
    What `Recorder` returns: says which call it came out of.
    """

    reduces_to_sql = False

    def __init__(self, event: str, model_name: str, name: str) -> None:
        """
        Set up a marker.

        Args:
            event: `created`, `altered` or `removed`.
            model_name: The model name the generator was given.
            name: The field name the generator was given.
        """

        self.event = event
        self.model_name = model_name
        self.name = name

    def deconstruct(self) -> tuple[str, list[Any], dict[str, Any]]:
        """
        Serialize the marker.
        """

        return "Marker", [self.event, self.model_name, self.name], {}

    def state_forwards(self, app_label: str, state: ProjectState) -> None:
        """
        Leave the state alone.
        """


class Recorder(MigrationGenerator):
    """
    Returns a `Marker` for every call, and keeps the contexts it saw.
    """

    contexts: list[tuple[str, FieldContext]] = []

    @override
    def created(self, context: FieldContext, field: models.Field[Any, Any]) -> Iterable[Operation]:
        """
        Mark a creation.
        """

        return self.mark("created", context)

    @override
    def altered(
        self, context: FieldContext, old: models.Field[Any, Any], new: models.Field[Any, Any]
    ) -> Iterable[Operation]:
        """
        Mark an alteration.
        """

        return self.mark("altered", context)

    @override
    def removed(self, context: FieldContext, field: models.Field[Any, Any]) -> Iterable[Operation]:
        """
        Mark a removal.
        """

        return self.mark("removed", context)

    def mark(self, event: str, context: FieldContext) -> list[Operation]:
        """
        Record the call and return its marker.
        """

        self.contexts.append((event, context))
        return [Marker(event, context.model_name, context.field_name)]


GENERATORS = {f"{__name__}.TaggedField": f"{__name__}.Recorder"}


@pytest.fixture(autouse=True)
def _recorder() -> Iterable[None]:
    """
    Register `Recorder` for `TaggedField`, with a clean record.
    """

    Recorder.contexts = []
    with override_settings(PINED={"MIGRATION_GENERATORS": GENERATORS}):
        yield


def state(*models_: ModelState) -> ProjectState:
    """
    A project holding `models_`.
    """

    project = ProjectState()
    for model in models_:
        project.add_model(model)
    return project


def model(name: str, **fields: models.Field[Any, Any]) -> ModelState:
    """
    A model of `otherapp`, with an id and `fields`.
    """

    return ModelState("otherapp", name, [("id", models.AutoField(primary_key=True)), *fields.items()])


def detect(before: ProjectState, after: ProjectState, **defaults: Any) -> list[Operation]:
    """
    The operations of `otherapp`, in order, as `makemigrations --dry-run`
    would generate them.
    """

    questioner = MigrationQuestioner(defaults=defaults, dry_run=True)
    changes = MigrationAutodetector(before, after, questioner)._detect_changes()
    return [operation for migration in changes.get("otherapp", []) for operation in migration.operations]


def describe(operations: list[Operation]) -> list[str]:
    """
    One short line per operation.
    """

    lines = []
    for operation in operations:
        if isinstance(operation, Marker):
            lines.append(f"{operation.event} {operation.model_name}.{operation.name}")
        else:
            lines.append(type(operation).__name__)
    return lines


def test_a_new_model_marks_its_field_after_creating_it() -> None:
    """
    The marker comes after the `CreateModel` that brings the field in.
    """

    operations = detect(state(), state(model("Terminal", tag=TaggedField())))

    assert describe(operations) == ["CreateModel", "created terminal.tag"]
    assert isinstance(operations[0], CreateModel)


def test_an_added_field_is_created() -> None:
    """
    A field added to an existing model is created, after its `AddField`.
    """

    before = state(model("Terminal"))
    after = state(model("Terminal", tag=TaggedField()))

    operations = detect(before, after)

    assert describe(operations) == ["AddField", "created terminal.tag"]
    assert isinstance(operations[0], AddField)


def test_an_unchanged_field_is_still_asked_about() -> None:
    """
    `altered` is called for every field on both sides: what counts as a
    change is the generator's to say.
    """

    before = state(model("Terminal", tag=TaggedField()))
    after = state(model("Terminal", tag=TaggedField()))

    assert describe(detect(before, after)) == ["altered terminal.tag"]


def test_a_removed_field_is_marked_before_it_goes() -> None:
    """
    The removal marker lands right before the `RemoveField`: the data is
    still there to read.
    """

    before = state(model("Terminal", tag=TaggedField(), other=models.IntegerField()))
    after = state(model("Terminal"))

    operations = detect(before, after)

    index = next(
        i for i, operation in enumerate(operations) if isinstance(operation, RemoveField) and operation.name == "tag"
    )
    assert describe(operations[index - 1 : index + 1]) == ["removed terminal.tag", "RemoveField"]


def test_a_deleted_model_marks_its_field_before_it_goes() -> None:
    """
    A field deleted along with its model goes before the `DeleteModel`.
    """

    operations = detect(state(model("Terminal", tag=TaggedField())), state())

    assert describe(operations) == ["removed terminal.tag", "DeleteModel"]
    assert isinstance(operations[1], DeleteModel)


def test_a_renamed_field_is_altered_under_both_names() -> None:
    """
    The context carries the old name and the new one, and the marker comes
    after the `RenameField`.
    """

    before = state(model("Terminal", tag=TaggedField()))
    after = state(model("Terminal", label=TaggedField()))

    operations = detect(before, after, ask_rename=True)

    assert describe(operations) == ["RenameField", "altered terminal.label"]
    assert isinstance(operations[0], RenameField)
    [(_, context)] = Recorder.contexts
    assert (context.field_name, context.old_field_name, context.renamed) == ("label", "tag", True)


def test_a_renamed_model_is_altered_under_both_names() -> None:
    """
    Same for the model: the marker comes after the `RenameModel`.
    """

    before = state(model("Terminal", tag=TaggedField()))
    after = state(model("Device", tag=TaggedField()))

    operations = detect(before, after, ask_rename_model=True)

    assert describe(operations) == ["RenameModel", "altered device.tag"]
    assert isinstance(operations[0], RenameModel)
    [(_, context)] = Recorder.contexts
    assert (context.model_name, context.old_model_name) == ("device", "terminal")


def test_a_field_changing_type_leaves_one_generator_for_the_other() -> None:
    """
    Into a type with no generator: removed before the `AlterField`. Out of
    one: created after it.
    """

    tagged = state(model("Terminal", tag=TaggedField()))
    plain = state(model("Terminal", tag=models.JSONField()))

    assert describe(detect(tagged, plain)) == ["removed terminal.tag", "AlterField"]
    assert describe(detect(plain, tagged)) == ["AlterField", "created terminal.tag"]
    assert isinstance(detect(plain, tagged)[0], AlterField)


def test_a_subclass_is_served_by_its_parents_generator() -> None:
    """
    The lookup walks the field type's MRO.
    """

    assert describe(detect(state(), state(model("Terminal", tag=SubTaggedField())))) == [
        "CreateModel",
        "created terminal.tag",
    ]


def test_none_switches_a_generator_off() -> None:
    """
    An entry of `None` beats a parent's generator.
    """

    with override_settings(PINED={"MIGRATION_GENERATORS": {**GENERATORS, f"{__name__}.SubTaggedField": None}}):
        operations = detect(state(), state(model("Terminal", tag=SubTaggedField())))

    assert describe(operations) == ["CreateModel"]


def test_another_app_named_leaves_this_one_alone() -> None:
    """
    `makemigrations otherapp` reaches no generator for any other app.
    """

    questioner = MigrationQuestioner(specified_apps={"someapp"}, dry_run=True)
    MigrationAutodetector(state(), state(model("Terminal", tag=TaggedField())), questioner)._detect_changes()

    assert Recorder.contexts == []


def test_a_path_that_does_not_import_is_an_error() -> None:
    """
    It is reported, not skipped.
    """

    with override_settings(PINED={"MIGRATION_GENERATORS": {f"{__name__}.TaggedField": "nowhere.Generator"}}):
        with pytest.raises(ImproperlyConfigured, match=r"nowhere\.Generator"):
            generators.registry()

        [error] = generators.check_generators()

    assert error.id == "pined.autodetector.E002"


def test_pined_without_the_key_registers_nothing() -> None:
    """
    `PINED` is shared by every part, so the other parts' keys alone are no
    registration.
    """

    with override_settings(PINED={"UPTIME_STAMP_PATH": "/run/myapp/uptime"}):
        assert generators.registry().entries == {}


@pytest.mark.parametrize(
    ("pined", "message"),
    [
        (["MIGRATION_GENERATORS"], r"^PINED must be a dict\.$"),
        ({"MIGRATION_GENERATORS": ["myapp.fields.EncryptedField"]}, r'^PINED\["MIGRATION_GENERATORS"\] must be'),
    ],
)
def test_a_setting_of_the_wrong_shape_is_an_error(pined: object, message: str) -> None:
    """
    Neither `PINED` nor its key is read as anything but a dict.
    """

    with override_settings(PINED=pined), pytest.raises(ImproperlyConfigured, match=message):
        generators.registry()


@isolate_apps("tests.testapp")
def test_a_field_without_a_generator_is_an_error() -> None:
    """
    `requires_migration_generator` with no entry for the type is reported;
    an entry of `None` is a decision, and is not.
    """

    class Gadget(models.Model):  # noqa: DJ008  # never rendered
        tag = TaggedField()

        class Meta:
            app_label = "testapp"

    app_config = SimpleNamespace(get_models=lambda: [Gadget])

    with override_settings(PINED={"MIGRATION_GENERATORS": {}}):
        [error] = generators.check_generators([cast("Any", app_config)])
    with override_settings(PINED={"MIGRATION_GENERATORS": {f"{__name__}.TaggedField": None}}):
        switched_off = generators.check_generators([cast("Any", app_config)])

    assert (error.id, error.obj) == ("pined.autodetector.E001", Gadget._meta.get_field("tag"))
    assert switched_off == []


def test_the_project_checks_out() -> None:
    """
    `testapp`'s `PydanticField`s are served by the entry in `tests.conf`.
    """

    with override_settings(PINED=conf.PINED):
        assert generators.check_generators() == []


class Pair(MigrationGenerator):
    """
    Returns two operations for a created field, the second depending on
    nothing of its own.
    """

    @override
    def created(self, context: FieldContext, field: models.Field[Any, Any]) -> Iterable[Operation]:
        """
        Mark the creation twice.
        """

        return [
            Marker("first", context.model_name, context.field_name),
            Marker("second", context.model_name, context.field_name),
        ]


class ElsewhereDependent(MigrationGenerator):
    """
    Returns an operation that waits for a model of another app.
    """

    @override
    def created(self, context: FieldContext, field: models.Field[Any, Any]) -> Iterable[Operation]:
        """
        Mark the creation, after `anotherapp.Owner` is created.
        """

        marker = Marker("created", context.model_name, context.field_name)
        marker._auto_deps = [OperationDependency("anotherapp", "owner", None, OperationDependency.Type.CREATE)]
        return [marker]


def test_the_operations_of_one_call_keep_their_order() -> None:
    """
    Each operation after the first depends on the one before it.
    """

    with override_settings(PINED={"MIGRATION_GENERATORS": {f"{__name__}.TaggedField": f"{__name__}.Pair"}}):
        operations = detect(state(), state(model("Terminal", tag=TaggedField())))

    assert describe(operations) == ["CreateModel", "first terminal.tag", "second terminal.tag"]


def test_a_dependency_on_another_app_is_kept() -> None:
    """
    What a generator put on its operation is waited for, the same as for
    django's own: the migration holding it depends on the other app's.
    """

    owner = ModelState("anotherapp", "Owner", [("id", models.AutoField(primary_key=True))])
    generators = {f"{__name__}.TaggedField": f"{__name__}.ElsewhereDependent"}
    with override_settings(PINED={"MIGRATION_GENERATORS": generators}):
        questioner = MigrationQuestioner(dry_run=True)
        after = state(model("Terminal", tag=TaggedField()), owner)
        changes = MigrationAutodetector(state(), after, questioner)._detect_changes()

    [marked] = [
        migration
        for migration in changes["otherapp"]
        if any(isinstance(operation, Marker) for operation in migration.operations)
    ]
    assert ("anotherapp", changes["anotherapp"][-1].name) in marked.dependencies


def test_a_dependency_of_our_own_is_answered_by_its_predicate() -> None:
    """
    `check_dependency` asks a `Matches` and nothing else, so django's
    closed list of kinds never sees one.
    """

    detector = MigrationAutodetector(ProjectState(), ProjectState())
    target = Marker("created", "terminal", "tag")
    dependency = generators.depends_on("otherapp", lambda operation: operation is target, "target")

    assert detector.check_dependency(target, dependency)
    assert not detector.check_dependency(Marker("created", "terminal", "tag"), dependency)


def test_the_wrap_goes_on_once() -> None:
    """
    `ready()` can run more than once; the wraps must not stack.
    """

    sort, check = MigrationAutodetector._sort_migrations, MigrationAutodetector.check_dependency

    assert generators.install()
    assert (MigrationAutodetector._sort_migrations, MigrationAutodetector.check_dependency) == (sort, check)
    assert getattr(sort, "_pined_migration_generators", False)
    assert getattr(check, "_pined_migration_generators", False)


def test_the_hooks_it_all_hangs_on_are_still_there() -> None:
    """
    `_sort_migrations` and `check_dependency` are django's, and
    load-bearing here.

    There is no public seam for adding operations after the generators have
    run and before migrations are built out of them, so one wrap goes on
    the method that sits between the two. And there is no public way to
    order an operation django does not know, so the other goes on the
    method that matches a dependency to an operation. The bet is that
    django keeps both, keeps calling the first from `_detect_changes`, and
    keeps asking the second for every dependency it orders or waits for —
    see the comment in `install` for why they looked like the safest ones
    to take.

    The tests around this one would fail either way; this one says which
    bet came due, and it is what the django matrix in CI is for.
    """

    sort = inspect.unwrap(MigrationAutodetector._sort_migrations)
    check = inspect.unwrap(MigrationAutodetector.check_dependency)

    assert set(inspect.signature(sort).parameters) == {"self"}
    assert set(inspect.signature(check).parameters) == {"self", "operation", "dependency"}
    assert "_sort_migrations" in inspect.getsource(MigrationAutodetector._detect_changes), (
        "`_detect_changes` no longer calls `_sort_migrations`, so nothing calls the wrap either"
    )
    for caller in (sort, MigrationAutodetector._build_migration_list):
        assert "check_dependency" in inspect.getsource(caller), (
            f"`{caller.__name__}` no longer asks `check_dependency`, so a dependency of ours orders nothing"
        )
