"""
A `json-schema-to-pydantic` model builder that rebuilds recursive schemas.

`json-schema-to-pydantic` 0.5.0 cannot rebuild two of the ways pydantic
writes a model that refers to itself:

- A `$ref` inside an `anyOf`, as `child: Node | None` produces.
  `CombinerHandler.handle_any_of` resolves the reference before handing it
  to the field builder, so the builder never learns that it is already
  building that definition, and recurses until Python stops it.
- A reference back to a definition that is not a model — a union of steps
  behind a `type` alias, say. The builder leaves such a reference as a
  forward reference named after the definition, then resolves forward
  references against the models it built, by class name. A union is not
  one of them, and the name never resolves.

Both are bugs of the library, and a future version may fix either. Each fix
here leans on the builder's private state, which is why the dependency is
pinned to one version: before moving the pin, check whether the new version
still needs this module at all.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Union, override

try:
    import pydantic
    from json_schema_to_pydantic.exceptions import CombinerError
    from json_schema_to_pydantic.handlers import CombinerHandler
    from json_schema_to_pydantic.model_builder import PydanticModelBuilder
except ImportError as exc:
    msg = 'To use PydanticField, install package with "pydantic-field" option: pined-django[pydantic-field].'
    raise ImportError(msg) from exc

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

HOLD = "#/pined/hold"
"""
A reference that is never resolved, held as "being built" for as long as
the outermost build runs, so the library's own rebuild never fires early.
"""


class Combiners(CombinerHandler):
    """
    `CombinerHandler` with an `anyOf` that leaves its references alone.
    """

    @override
    def handle_any_of(
        self,
        schemas: Sequence[Mapping[str, Any]],
        root_schema: Mapping[str, Any],
        allow_undefined_array_items: bool = False,
        allow_undefined_type: bool = False,
        populate_by_name: bool = False,
    ) -> Any:
        """
        Allow any of `schemas`, handing a `$ref` to the field builder as it is.

        Resolving it here is the first bug: the field builder only detects a
        recursive reference while it can still see the reference.
        """

        if not schemas:
            raise CombinerError("anyOf must contain at least one schema")

        arms = tuple(
            self.recursive_field_builder(
                schema,
                root_schema,
                allow_undefined_array_items,
                allow_undefined_type,
                populate_by_name,
            )
            for schema in schemas
        )
        # Built at runtime, out of types and forward-reference names alike: `|`
        # takes no names, and a type checker sees a tuple where a type goes.
        # pyrefly: ignore[not-a-type]
        return Union[arms]  # noqa: UP007


class RecursiveModelBuilder(PydanticModelBuilder[pydantic.BaseModel]):
    """
    `PydanticModelBuilder` that finishes a recursive model in one pass.
    """

    def __init__(self, *args, **kwargs) -> None:
        """
        Set up the builder, with `Combiners` in place of the library's own.
        """

        super().__init__(*args, **kwargs)
        library = self.combiner_handler
        self.combiner_handler = Combiners(
            type_resolver=library.type_resolver,
            constraint_builder=library.constraint_builder,
            reference_resolver=library.reference_resolver,
            recursive_field_builder=self._get_field_type,
            field_info_builder=self._build_field_info,
            name_sanitizer=self._sanitize_field_name,
        )
        self._depth = 0

    @override
    def create_pydantic_model(self, schema: dict[str, Any], root_schema: Any = None, *args, **kwargs) -> Any:
        """
        Build the model for `schema`, resolving its forward references last.

        The library resolves them as soon as no definition is being built,
        and only against the models. Holding `HOLD` keeps that from firing,
        and the outermost call resolves them once against every definition
        instead — which is the second bug.
        """

        outermost = not self._depth
        if outermost:
            self._building_models.add(HOLD)
        self._depth += 1
        try:
            model = super().create_pydantic_model(schema, root_schema, *args, **kwargs)
        finally:
            self._depth -= 1
            if outermost:
                self._building_models.discard(HOLD)

        if outermost:
            self._resolve_forward_references(model)
        return model

    def _resolve_forward_references(self, root: Any) -> None:
        """
        Rebuild every model built, with each definition known by its name.

        A forward reference is named after the definition's key in `$defs`,
        whatever the definition turned out to be — a model or anything else.

        Args:
            root: What the outermost build returned: a model, or a union of
                them for a union-rooted schema, which needs no rebuild.
        """

        built = {**self._resolved_ref_types, **self._model_cache}
        namespace = {ref.rsplit("/", 1)[-1]: value for ref, value in built.items()}

        for model in {*self._models_to_rebuild, *self._model_cache.values(), root}:
            if isinstance(model, type) and issubclass(model, pydantic.BaseModel):
                model.model_rebuild(force=True, _types_namespace=namespace)
        self._models_to_rebuild.clear()
