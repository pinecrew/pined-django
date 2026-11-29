"""
Migration operations for custom field types, from django's own autodetector.

Django's autodetector notices only what a field's `deconstruct()` tells it,
and has no public seam for adding operations of one's own. This module wraps
the private method that sits between the operation generators and the
migrations built out of them, and hands every field whose type is registered
in the `PINED_MIGRATION_GENERATORS` setting to its `MigrationGenerator`. It
also wraps the method that tells whether an operation satisfies a dependency,
so the operations a generator returns take part in django's own ordering.

The wrap goes on `MigrationAutodetector` itself, when the `pined.django` app
is ready. So it works with django's own `makemigrations` and `migrate`, with
any command or autodetector subclass a third-party app brings, and with a
test that builds an autodetector by hand.

Example:
    ```python
    PINED_MIGRATION_GENERATORS = {
        "myapp.fields.EncryptedField": "myapp.generators.EncryptedGenerator",
        # switch off the generator a field type has by default
        "pined.django.db.models.PydanticField": None,
    }
    ```
"""

from __future__ import annotations

import functools
import operator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast, override

from django.conf import settings
from django.core import checks
from django.core.exceptions import ImproperlyConfigured
from django.core.signals import setting_changed
from django.db.migrations import operations
from django.db.migrations.autodetector import MigrationAutodetector, OperationDependency
from django.utils.module_loading import import_string

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from django.apps import AppConfig
    from django.db import models
    from django.db.migrations.operations.base import Operation
    from django.db.migrations.questioner import MigrationQuestioner

__all__ = ["SETTING", "FieldContext", "MigrationGenerator", "install"]

SETTING: Final = "PINED_MIGRATION_GENERATORS"

DEFAULTS: Final[dict[str, str | None]] = {
    "pined.django.db.models.PydanticField": "pined.django.db.pydantic_field.migrations.PydanticFieldGenerator",
}
"""
Generators every project gets, merged under the setting.

An entry applies only where its field type imports: a field that cannot be
imported cannot be on a model either, and that is how a default for an
optional extra stays out of an install without it. A generator that does
not import while its field does is an error all the same.
"""

REQUIRES_GENERATOR: Final = "requires_migration_generator"
"""
The attribute a field type sets to `True` to have `manage.py check` insist
on a generator for it.
"""

_WRAPPED: Final = "_pined_migration_generators"


@dataclass(frozen=True)
class FieldContext:
    """
    Where a field sits, and the autodetector run that found it.

    The names are the ones in force at the point the generated operations
    land: for a field that was created or altered, the current ones; for a
    removed one, its model's current name — a model renamed in the same run
    is renamed before the field goes — and the field's last name.
    `old_model_name`/`old_field_name` are the names the field had before the
    run, and differ from the others only for a rename.
    """

    detector: MigrationAutodetector
    app_label: str
    model_name: str
    field_name: str
    old_model_name: str
    old_field_name: str

    @property
    def questioner(self) -> MigrationQuestioner:
        """
        The questioner of the run, to ask the user things through.
        """

        return self.detector.questioner

    @property
    def dry_run(self) -> bool:
        """
        Whether the run must leave the disk alone.

        True unless the questioner says outright that this is no dry run.
        Only `makemigrations` does: `migrate` asks the autodetector whether
        anything changed with a questioner that leaves `dry_run` unset, and
        so does a test that builds an autodetector by hand.
        """

        return self.questioner.dry_run is not False

    @property
    def renamed(self) -> bool:
        """
        Whether the field or its model was renamed in this run.
        """

        return (self.model_name, self.field_name) != (self.old_model_name, self.old_field_name)


class MigrationGenerator:
    """
    Builds the operations a field type needs beyond django's own.

    Subclass it and register the subclass in `PINED_MIGRATION_GENERATORS`
    against a field type. One instance serves a whole autodetector run, and
    is built with no arguments.

    Every method returns the operations to add, in order, and returns none
    by default. They land in the field's app, ordered against django's own
    operations by dependencies:

    - `created`: after the operation that brings the field in — its
      `CreateModel`, its `AddField`, or the `AlterField` that changes it
      into this generator's type;
    - `altered`: after the `AlterField` of the field and the `RenameField`
      that gave it its current name, if there are any;
    - `removed`: before the operation that takes the field away — its
      `RemoveField`, its model's `DeleteModel`, or the `AlterField` that
      changes it into a type this generator does not serve. The field and
      its data are still there.

    Wherever they land, they land after a `RenameModel` of their model.
    """

    def created(self, context: FieldContext, field: models.Field[Any, Any]) -> Iterable[Operation]:  # noqa: ARG002  # for subclasses to use
        """
        Operations for a field that is new: on a new model, added to an
        existing one, or changed into this generator's type.

        Args:
            context: Where the field is.
            field: The field as the models have it now.

        Returns:
            Operations to add after the field is created.
        """

        return ()

    def altered(
        self,
        context: FieldContext,  # noqa: ARG002  # for subclasses to use
        old: models.Field[Any, Any],  # noqa: ARG002
        new: models.Field[Any, Any],  # noqa: ARG002
    ) -> Iterable[Operation]:
        """
        Operations for a field present before and after the run.

        Called for every such field, changed or not, since what counts as
        a change is the generator's to say. A renamed field is passed
        here too, with `context.renamed` set.

        Args:
            context: Where the field is.
            old: The field as the migrations left it.
            new: The field as the models have it now.

        Returns:
            Operations to add after the field is altered.
        """

        return ()

    def removed(self, context: FieldContext, field: models.Field[Any, Any]) -> Iterable[Operation]:  # noqa: ARG002  # for subclasses to use
        """
        Operations for a field that goes away: removed, deleted with its
        model, or changed into a type this generator does not serve.

        Args:
            context: Where the field is.
            field: The field as the migrations left it.

        Returns:
            Operations to add right before the field is removed.
        """

        return ()


class _Missing:
    """
    No entry at all, as opposed to an entry switched off with `None`.
    """


MISSING: Final = _Missing()

type Entry = type[MigrationGenerator] | _Missing | None


@dataclass(frozen=True)
class Registry:
    """
    `PINED_MIGRATION_GENERATORS` merged over `DEFAULTS`, imported.
    """

    entries: dict[type[models.Field[Any, Any]], type[MigrationGenerator] | None]

    def lookup(self, field_type: type[models.Field[Any, Any]]) -> Entry:
        """
        The entry of the closest registered class in `field_type`'s MRO.

        So a subclass of a registered field is served by its parent's
        generator, unless it has an entry of its own.

        Returns:
            The generator, `None` if it was switched off, or `MISSING`.
        """

        for klass in field_type.__mro__:
            if klass in self.entries:
                return self.entries[klass]
        return MISSING


@functools.cache
def registry() -> Registry:
    """
    Import the setting, once per value of it.

    Raises:
        ImproperlyConfigured: The setting is not a mapping, or one of its
            own entries does not import.
    """

    configured = getattr(settings, SETTING, {})
    if not isinstance(configured, dict):
        msg = f"{SETTING} must be a dict of field paths to generator paths or None."
        raise ImproperlyConfigured(msg)

    entries: dict[type[models.Field[Any, Any]], type[MigrationGenerator] | None] = {}
    for field_path, generator_path in {**DEFAULTS, **configured}.items():
        try:
            field_type = import_string(field_path)
        except ImportError as exc:
            if field_path not in configured:
                continue
            msg = f"{SETTING}: cannot import field {field_path!r}: {exc}"
            raise ImproperlyConfigured(msg) from exc

        generator = None
        if generator_path is not None:
            try:
                generator = import_string(generator_path)
            except ImportError as exc:
                msg = f"{SETTING}: cannot import generator {generator_path!r} for {field_path!r}: {exc}"
                raise ImproperlyConfigured(msg) from exc

        entries[field_type] = generator
    return Registry(entries)


def _setting_changed(*, setting: str, **kwargs: Any) -> None:
    """
    Forget the imported setting when a test overrides it.
    """

    if setting == SETTING:
        registry.cache_clear()


setting_changed.connect(_setting_changed)


@dataclass(frozen=True, eq=False)
class Matches:
    """
    A dependency kind of our own: whatever operation `predicate` accepts.

    Goes into the `type` of a django `OperationDependency`, whose own kinds
    are a closed enum matched against django's own operation classes. The
    wrap on `check_dependency` asks this one instead, and so an operation
    can depend on an operation django knows nothing about, or make one of
    django's depend on it.

    Compared by identity, as is the predicate it holds: two of these never
    stand for the same dependency by accident.
    """

    predicate: Callable[[Operation], bool]
    description: str

    @override
    def __repr__(self) -> str:
        return f"Matches({self.description})"


def depends_on(app_label: str, predicate: Callable[[Operation], bool], description: str) -> OperationDependency:
    """
    A dependency on every operation of `app_label` that `predicate` accepts.

    Args:
        app_label: The app the operations are in. Only an operation of the
            same app is ordered by it; one of another app is waited for.
        predicate: Says whether an operation is one depended on.
        description: What the dependency stands for, for its `repr`.

    Returns:
        The dependency, to add to an operation's dependencies.
    """

    # The model and field names are read by django's own kinds only; the
    # description goes where a `repr` shows it.
    # Not one of django's kinds, on purpose: the wrap on `check_dependency`
    # takes it before django's own branches would reject it.
    kind = cast("Any", Matches(predicate, description))
    return OperationDependency(app_label, description, None, kind)


class _Run:
    """
    One autodetector run's worth of generator calls.
    """

    def __init__(self, detector: MigrationAutodetector, entries: Registry) -> None:
        self.detector = detector
        self.entries = entries
        self.instances: dict[type[MigrationGenerator], MigrationGenerator] = {}

    def generator(self, field: models.Field[Any, Any]) -> MigrationGenerator | None:
        """
        The generator instance for `field`'s type, if it has one.
        """

        entry = self.entries.lookup(type(field))
        if entry is None or isinstance(entry, _Missing):
            return None
        if entry not in self.instances:
            self.instances[entry] = entry()
        return self.instances[entry]

    def collect(self) -> None:
        """
        Call the generators for every field of every model django tracks.

        The model keys are django's own: managed, not proxies, not in an
        unmigrated app. By the time this runs, django has already folded
        renamed models into `old_model_keys` under their new names.
        """

        detector = cast("Any", self.detector)
        specified: set[str] = detector.questioner.specified_apps
        renamed_models: dict[tuple[str, str], str] = detector.renamed_models
        old_keys: set[tuple[str, str]] = detector.old_model_keys
        new_keys: set[tuple[str, str]] = detector.new_model_keys

        for app_label, model_name in sorted(new_keys | old_keys):
            if specified and app_label not in specified:
                continue

            if (app_label, model_name) not in old_keys:
                self.model_created(app_label, model_name)
            elif (app_label, model_name) not in new_keys:
                self.model_deleted(app_label, model_name)
            else:
                old_model_name = renamed_models.get((app_label, model_name), model_name)
                self.model_kept(app_label, model_name, old_model_name)

    def model_created(self, app_label: str, model_name: str) -> None:
        """
        Every field of a new model is created.
        """

        for field_name, field in self.detector.to_state.models[app_label, model_name].fields.items():
            context = FieldContext(self.detector, app_label, model_name, field_name, model_name, field_name)
            self.created(context, field)

    def model_deleted(self, app_label: str, model_name: str) -> None:
        """
        Every field of a deleted model is removed.
        """

        for field_name, field in self.detector.from_state.models[app_label, model_name].fields.items():
            context = FieldContext(self.detector, app_label, model_name, field_name, model_name, field_name)
            self.removed(context, field)

    def model_kept(self, app_label: str, model_name: str, old_model_name: str) -> None:
        """
        Pair up the fields of a model present on both sides, renames
        included.
        """

        renamed_fields: dict[tuple[str, str, str], str] = cast("Any", self.detector).renamed_fields
        old_fields = self.detector.from_state.models[app_label, old_model_name].fields
        new_fields = self.detector.to_state.models[app_label, model_name].fields

        paired: set[str] = set()
        for field_name, new in new_fields.items():
            old_field_name = renamed_fields.get((app_label, model_name, field_name), field_name)
            old = old_fields.get(old_field_name)
            context = FieldContext(self.detector, app_label, model_name, field_name, old_model_name, old_field_name)
            if old is None:
                self.created(context, new)
                continue

            paired.add(old_field_name)
            self.pair(context, old, new)

        for field_name, old in old_fields.items():
            if field_name not in paired:
                context = FieldContext(self.detector, app_label, model_name, field_name, old_model_name, field_name)
                self.removed(context, old)

    def pair(self, context: FieldContext, old: models.Field[Any, Any], new: models.Field[Any, Any]) -> None:
        """
        A field on both sides is altered — unless its type moved to
        another generator, in which case it leaves one and joins the other.
        """

        old_generator = self.generator(old)
        new_generator = self.generator(new)
        if new_generator is not None and old_generator is new_generator:
            self.add(context, new_generator.altered(context, old, new), after=(_alters, _renames))
            return

        if old_generator is not None:
            # Gone from this generator's care while the field stays: what
            # takes it away is django's `AlterField`.
            self.add(context, old_generator.removed(context, old), before=(_alters,))
        if new_generator is not None:
            self.add(context, new_generator.created(context, new), after=(_creates, _alters))

    def created(self, context: FieldContext, field: models.Field[Any, Any]) -> None:
        """
        Hand a new field to its generator.
        """

        if (generator := self.generator(field)) is not None:
            self.add(context, generator.created(context, field), after=(_creates,))

    def removed(self, context: FieldContext, field: models.Field[Any, Any]) -> None:
        """
        Hand a removed field to its generator.
        """

        if (generator := self.generator(field)) is not None:
            self.add(context, generator.removed(context, field), before=(_removes,))

    def add(
        self,
        context: FieldContext,
        generated: Iterable[Operation],
        *,
        after: Sequence[Callable[[FieldContext, Operation], bool]] = (),
        before: Sequence[Callable[[FieldContext, Operation], bool]] = (),
    ) -> None:
        """
        Add a generator's operations to the field's app, with the
        dependencies that put them where they go.

        Every operation comes after its model's `RenameModel`, since the
        names in `context` are the ones in force after it, and after the
        operation the generator returned before it, so they stay in the
        order they came. An operation that already carries dependencies
        keeps them — one on another app's operation is waited for, the same
        as django's own.

        Args:
            context: Where the field is.
            generated: What the generator returned.
            after: Kinds of django operation on the field that the first of
                the operations has to follow.
            before: Kinds of django operation on the field that have to
                follow the last of the operations.
        """

        detector = cast("Any", self.detector)
        app_label = context.app_label
        previous: Operation | None = None
        for operation in generated:
            dependencies = [*getattr(operation, "_auto_deps", ())]
            dependencies.append(depends_on(app_label, functools.partial(_renames_model, context), "renamed model"))
            if previous is None:
                dependencies.extend(
                    depends_on(app_label, functools.partial(kind, context), kind.__name__.strip("_")) for kind in after
                )
            else:
                dependencies.append(depends_on(app_label, functools.partial(operator.is_, previous), "previous"))

            # Appended rather than prepended: with nothing else to go on,
            # django's sort keeps operations in the order they came.
            detector.add_operation(app_label, operation, dependencies=dependencies)
            previous = operation

        if previous is None or not before:
            return

        last = previous
        for operation in detector.generated_operations[app_label]:
            if any(kind(context, operation) for kind in before):
                # A new list, not an append: django hands one list of
                # dependencies to several operations at times.
                operation._auto_deps = [
                    *operation._auto_deps,
                    depends_on(app_label, functools.partial(operator.is_, last), "generated"),
                ]


def _removes(context: FieldContext, operation: Operation) -> bool:
    """
    Whether `operation` takes away the field or its model.
    """

    if isinstance(operation, operations.RemoveField):
        return _is_field(context, operation)
    if isinstance(operation, operations.DeleteModel):
        return operation.name_lower == context.model_name.lower()
    return False


def _creates(context: FieldContext, operation: Operation) -> bool:
    """
    Whether `operation` brings the field in.
    """

    if isinstance(operation, operations.AddField):
        return _is_field(context, operation)
    if isinstance(operation, operations.CreateModel):
        return operation.name_lower == context.model_name.lower() and any(
            name.lower() == context.field_name.lower() for name, _ in operation.fields
        )
    return False


def _renames(context: FieldContext, operation: Operation) -> bool:
    """
    Whether `operation` gives the field its current name.
    """

    return (
        isinstance(operation, operations.RenameField)
        and operation.model_name_lower == context.model_name.lower()
        and operation.new_name_lower == context.field_name.lower()
    )


def _renames_model(context: FieldContext, operation: Operation) -> bool:
    """
    Whether `operation` gives the field's model its current name.
    """

    return isinstance(operation, operations.RenameModel) and operation.new_name_lower == context.model_name.lower()


def _alters(context: FieldContext, operation: Operation) -> bool:
    """
    Whether `operation` alters the field.
    """

    return isinstance(operation, operations.AlterField) and _is_field(context, operation)


def _is_field(
    context: FieldContext, operation: operations.AddField | operations.RemoveField | operations.AlterField
) -> bool:
    """
    Whether a field operation is about the field in `context`.
    """

    return (
        operation.model_name_lower == context.model_name.lower() and operation.name_lower == context.field_name.lower()
    )


def generate_operations(detector: MigrationAutodetector) -> None:
    """
    Run every registered generator against `detector`, and add what they
    return to its operations, ahead of the sort.
    """

    entries = registry()
    if not entries.entries:
        return

    _Run(detector, entries).collect()


def install() -> bool:
    """
    Wrap `MigrationAutodetector._sort_migrations` and `check_dependency`,
    once.

    Returns:
        Whether both wraps are in place. False only if django no longer has
        one of the methods, which `manage.py check` then reports.
    """

    # Imagine: you want to add a new type of detectable changes that requires
    # migrations. You crack open MigrationAutodetector's code, and lo and
    # behold — you realize that it wouldn't be so simple. You see that there
    # are two distinct ways. The first one is: make all your superb detection
    # inside the `changes` method right after calling `super().changes(...)`.
    # But that returns already done-and-dusted list of all the needed migrations
    # — they're sorted, deduplicated, and have a bow on top. Tinkering with that
    # is not a walk in a park, plus there might be no migrations whatsoever if
    # the autodetector didn't find any changes represented by default
    # operations. Hence, you take road número dos: dive into the detector's
    # inner underscore-prefixed API, specifically, into the `_detect_changes`
    # method. But when you read the code, you realize — there's no magic method
    # like `generate_extra_operations` tucked between of default generations,
    # that could save the day by letting you override it. No — it's just a roll
    # call of all the standard operation generators, followed immediately by
    # operations sorting and migrations optimizers. Woe is us, cry me a river.
    # Oh, wait. There's *sorting* function that gets called *right after* all
    # the generators? What if — listen, what if we sneak our changes detection
    # into it, *before* calling the original? So, ladies and gentlemen, feast
    # your eyes on our savior — `_sort_migrations`, let's give it a round of
    # applause! Because of this little gem of a method, we can work directly
    # with `generated_operations` dictionary, containing `Operation` lists
    # instead of `Migration` lists. Hurray!
    #
    # But, in all seriousness, I couldn't find a better way to append new
    # operations *before* migrations are created. `_sort_migrations` looks like
    # one of the "stablest" methods, so it's better to choose it rather than
    # overriding one of generators.

    #
    # Then the sort itself. It orders operations by dependencies, and a
    # dependency names a kind of operation from a closed list that
    # `check_dependency` matches against django's own classes — so nothing
    # could depend on an operation of ours, and nothing of ours could go
    # *before* one of django's. Hence the second wrap: a dependency whose
    # kind is `Matches` is answered by its own predicate.

    sort = getattr(MigrationAutodetector, "_sort_migrations", None)
    check = getattr(MigrationAutodetector, "check_dependency", None)
    if sort is None or check is None:
        return False
    if _wrapped():
        return True

    @functools.wraps(sort)
    def _sort_migrations(self: MigrationAutodetector) -> None:
        generate_operations(self)
        sort(self)

    @functools.wraps(check)
    def check_dependency(self: MigrationAutodetector, operation: Operation, dependency: Any) -> bool:
        kind = getattr(dependency, "type", None)
        if isinstance(kind, Matches):
            return kind.predicate(operation)
        return check(self, operation, dependency)

    for name, wrap in (("_sort_migrations", _sort_migrations), ("check_dependency", check_dependency)):
        setattr(wrap, _WRAPPED, True)
        setattr(MigrationAutodetector, name, wrap)
    return True


def _wrapped() -> bool:
    """
    Whether both methods carry the wrap.
    """

    return all(
        getattr(getattr(MigrationAutodetector, name, None), _WRAPPED, False)
        for name in ("_sort_migrations", "check_dependency")
    )


def check_generators(app_configs: Sequence[AppConfig] | None = None, **kwargs: Any) -> list[checks.CheckMessage]:
    """
    Report a setting that does not import, and a field left without the
    generator it says it needs.

    A field type asks for one by setting `requires_migration_generator`. An
    entry of `None` counts as an answer: switching a generator off is a
    decision, not an oversight.
    """

    from django.apps import apps

    try:
        entries = registry()
    except ImproperlyConfigured as exc:
        return [checks.Error(str(exc), id="pined.django.E004")]

    errors: list[checks.CheckMessage] = []
    if entries.entries and not _wrapped():
        errors.append(
            checks.Error(
                "Migration generators are registered, but django's autodetector could not be wrapped.",
                hint="This version of django lacks `MigrationAutodetector._sort_migrations` or `check_dependency`.",
                id="pined.django.E005",
            )
        )

    configs = app_configs if app_configs is not None else apps.get_app_configs()
    fields = (
        field
        for app_config in configs
        for model in app_config.get_models()
        for field in (*model._meta.local_fields, *model._meta.local_many_to_many)
    )
    errors.extend(
        checks.Error(
            f"{type(field).__name__} needs a migration generator, and none is registered for it.",
            hint=f"Add an entry for its type to {SETTING}, or None to go without one.",
            obj=field,
            id="pined.django.E003",
        )
        for field in fields
        if getattr(field, REQUIRES_GENERATOR, False) and isinstance(entries.lookup(type(field)), _Missing)
    )
    return errors
