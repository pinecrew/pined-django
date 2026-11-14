# Changelog

What changed between releases, for whoever upgrades. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
tags.

## 0.2.0 — 2026-11-14

### Added

- `PydanticField` now works with models that refer to themselves, like a
  `Node` model with `child: Node | None`, `children: list[Node]` or a union of
  models behind a `type` alias. Due to this change, `json-schema-to-pydantic`
  is pinned to 0.5.0 (was `>=0.4.11`).

### Changed

- `AlterPydantic` now validates rows with the model itself if the model has the
  target schema. That means its validators and serializers run as they do
  in your code, and the model is not rebuilt from its schema.
- `AlterPydantic` now skips a table where no row holds a value, without
  rebuilding any model for it.

### Removed

- The reference cycle check, `pined.django.E002`.

### Fixed

- `AlterPydantic` failed on every row of a field whose model is a `RootModel`
  over a union.
- `pined.django.E001` missed an aliased field in a model reached through a
  `type` alias.
- `PydanticField` takes a lazy translation string as `verbose_name` without a
  type checker complaining.

## 0.1.0 — 2026-09-01

First release.
