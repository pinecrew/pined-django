"""
System checks for a `PydanticField` and the Pydantic model behind it.

Not every Pydantic model survives the round trip a `PydanticField` puts it
through: values are dumped by field name, while migrations rebuild historical
versions of the model from its JSON schema. An alias puts the two under
different names, so it is reported as a Django system check instead of
blowing up much later, in the middle of a migration.

The same goes for a project that lacks the autodetector app: its schema
changes would never reach a migration, and nothing else would say so. That
one is about the project rather than a field, so it is a check of its own,
registered on import, and reported once however many fields there are.
"""

from __future__ import annotations

import collections
from typing import TYPE_CHECKING, Any, TypeAliasType, get_args, get_origin

from django.apps import apps
from django.core import checks

try:
    import pydantic
except ImportError as exc:
    msg = 'To use PydanticField, install package with "pydantic-field" option: pined-django[pydantic-field].'
    raise ImportError(msg) from exc

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from django.apps import AppConfig
    from django.db.models import Field

ALIAS_ERROR = "pined.django.E001"
# Not E003: until 0.3 that id meant a field type lacking its migration
# generator, now `pined.autodetector.E001`, and a project silencing the old
# meaning must not silence this one with it.
MISSING_APP_ERROR = "pined.django.E006"

AUTODETECTOR_APP = "pined.django.autodetector"


def iter_nested_models(
    annotation: Any, aliases: frozenset[TypeAliasType] = frozenset()
) -> Iterator[type[pydantic.BaseModel]]:
    """
    Yield every Pydantic model mentioned in `annotation`.

    Digs through whatever the annotation is wrapped in — unions, generics,
    `Annotated`, `type` aliases — since `list[dict[str, Inner]]` references
    `Inner` just as much as a bare `Inner` does.

    An alias is followed into its value, which `get_args` never looks at: a
    walk that stops at the alias misses every model behind it.

    Args:
        annotation: A resolved field annotation, as pydantic stores it.
        aliases: Aliases already being followed, so one that names itself
            with no model in between is not walked forever.

    Yields:
        Pydantic model classes, in the order they appear.
    """

    if isinstance(annotation, type) and issubclass(annotation, pydantic.BaseModel):
        yield annotation
        return

    if isinstance(annotation, TypeAliasType):
        if annotation not in aliases:
            yield from iter_nested_models(annotation.__value__, aliases | {annotation})
        return

    # `Alias[Inner]`: the arguments are walked below, the alias's own value here
    origin = get_origin(annotation)
    if isinstance(origin, TypeAliasType):
        yield from iter_nested_models(origin, aliases)

    for arg in get_args(annotation):
        yield from iter_nested_models(arg, aliases)


def resolved_fields(model: type[pydantic.BaseModel]) -> dict[str, pydantic.fields.FieldInfo]:
    """
    `model`'s fields, with forward references resolved where they can be.

    A model naming one that is defined further down the module stays
    incomplete until something rebuilds it, and until then its annotations
    are `ForwardRef`s — nothing a walk can follow into. Checks run once
    every module is imported, so the rebuild is free by the time it
    happens here.

    Args:
        model: The model to take the fields off.

    Returns:
        The field name to `FieldInfo` mapping pydantic keeps.
    """

    model.model_rebuild(raise_errors=False)
    return model.model_fields


def iter_aliased_fields(model: type[pydantic.BaseModel]) -> Iterator[tuple[type[pydantic.BaseModel], str]]:
    """
    Yield `(owner, field_name)` for every aliased field reachable from `model`.

    Args:
        model: The model to walk, nested models included.

    Yields:
        The model a field belongs to, paired with the field's own name — not
        its alias, which is exactly what makes the pair worth reporting.
    """

    visited: set[type[pydantic.BaseModel]] = set()
    queue = collections.deque([model])

    while queue:
        current = queue.popleft()
        if current in visited:
            continue
        visited.add(current)

        for field_name, info in resolved_fields(current).items():
            if info.alias or info.validation_alias or info.serialization_alias:
                yield current, field_name
            queue.extend(iter_nested_models(info.annotation))


def check_model(model: type[pydantic.BaseModel], obj: Field[Any, Any] | None = None) -> list[checks.Error]:
    """
    Report the ways `model` cannot be stored in a `PydanticField`.

    Args:
        model: The Pydantic model the field was declared with.
        obj: The field itself, so `manage.py check` can point at it.

    Returns:
        One error per aliased field. An empty list means the model
        round-trips fine.
    """

    return [
        checks.Error(
            f"Pydantic field '{owner.__name__}.{field_name}'"
            f"{'' if owner is model else f" (nested in '{model.__name__}')"} has an alias.",
            hint=(
                "PydanticField dumps values by field name, while the JSON schema it records for migrations "
                "names the same field by its alias, so stored data and its schema disagree. Drop the alias "
                "or store the model in a plain JSONField."
            ),
            obj=obj,
            id=ALIAS_ERROR,
        )
        for owner, field_name in iter_aliased_fields(model)
    ]


def iter_pydantic_fields(app_configs: Sequence[AppConfig] | None = None) -> Iterator[Field[Any, Any]]:
    """
    Yield every `PydanticField` declared on the models of `app_configs`.

    Args:
        app_configs: The apps to look in, as `manage.py check` passes them;
            `None` stands for every installed app.

    Yields:
        The fields, model by model.
    """
    from .field import PydanticField

    configs = apps.get_app_configs() if app_configs is None else app_configs
    for config in configs:
        for model in config.get_models():
            for field in model._meta.local_fields:
                if isinstance(field, PydanticField):
                    yield field


@checks.register(checks.Tags.models)
def check_autodetector_app(app_configs: Sequence[AppConfig] | None = None, **kwargs: Any) -> list[checks.Error]:
    """
    Report a project that has `PydanticField` but not the autodetector app.

    Args:
        app_configs: The apps `manage.py check` was asked about, or `None`
            for all of them.
        **kwargs: What else the check framework passes, unused.

    Returns:
        A single error, pointing at the first `PydanticField` found, if the
        app is missing from `INSTALLED_APPS`; an empty list otherwise.
    """

    if apps.is_installed(AUTODETECTOR_APP):
        return []

    field = next(iter_pydantic_fields(app_configs), None)
    if field is None:
        return []

    return [
        checks.Error(
            f"PydanticField needs the '{AUTODETECTOR_APP}' app.",
            hint=(
                f"Add '{AUTODETECTOR_APP}' to INSTALLED_APPS. Without it, makemigrations writes no AlterPydantic "
                "when the Pydantic model changes, so stored data is never migrated to the new schema."
            ),
            obj=field,
            id=MISSING_APP_ERROR,
        )
    ]
