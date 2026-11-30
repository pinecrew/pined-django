# Changelog

What changed between releases of `pined-django`, for whoever upgrades. From
0.3.0 on it is the package that installs the five others, and each of them has
a changelog of its own. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
`meta-*` tags, and before 0.3.0 the `v*` ones.

## Unreleased

### Breaking changes

- `pined-django` is split into five distributions, and moves files between them:
  uninstall it before you upgrade from 0.2, or the upgrade can delete the new
  parts' files along with the old ones.

  ```bash
  pip uninstall pined-django
  pip install pined-django
  ```

  The README's
  [Migrating from 0.2](https://github.com/pinecrew/pined-django#migrating-from-02)
  has the same for uv, and how to repair an upgrade that went without it.
- `"pined.django"` is no longer an app. Put the apps of the parts in its place:
  `"pined.django.autodetector"` for the migration generators, and
  `"pined.django.commands"` for `chain`, `create_admin` and `uptime`.

  ```python
  INSTALLED_APPS = [..., "pined.django.autodetector", "pined.django.commands"]
  ```
- A project with `PydanticField` must register its migration generator in the
  new `PINED["MIGRATION_GENERATORS"]` setting for `AlterPydantic` to be
  generated. Nothing is registered by default.

  ```python
  PINED = {
      "MIGRATION_GENERATORS": {
          "pined.django.db.models.PydanticField": "pined.django.db.pydantic_field.migrations.PydanticFieldGenerator",
      },
  }
  ```
- The `settings` and `pydantic-field` extras are gone: `pined-django` installs
  every part, pydantic included. A project that wants only one installs it by
  its own name.

### Changed

- Each of the five parts is required within one minor version, `>=0.3.0,<0.4`:
  a part that breaks its API does so in a new minor version, which takes a
  release of `pined-django` to reach.
- Every module of `pined-django` moved to a distribution of its own, which
  `pined-django` depends on; it has no modules left. The import paths of
  `pined.django.logging`, `pined.django.admin`, `pined.django.settings`,
  `pined.django.utils.nested`, `pined.django.db.models`,
  `pined.django.db.migrations` and `pined.django.serializers.json` are the
  same, and so are those already written into migrations. The command modules
  moved: `pined.django.management.commands.*` is now
  `pined.django.commands.management.commands.*`.
  - [`pined-django-autodetector`](https://github.com/pinecrew/pined-django/tree/main/packages/autodetector):
    `pined.django.autodetector`, the migration generators.
  - [`pined-django-commands`](https://github.com/pinecrew/pined-django/tree/main/packages/commands):
    `pined.django.commands`, the management commands.
  - [`pined-django-pydantic-field`](https://github.com/pinecrew/pined-django/tree/main/packages/pydantic-field):
    `pined.django.db.models` and `pined.django.db.migrations`, `PydanticField`
    and `AlterPydantic`.
  - [`pined-django-settings`](https://github.com/pinecrew/pined-django/tree/main/packages/settings):
    `pined.django.settings`.
  - [`pined-django-utils`](https://github.com/pinecrew/pined-django/tree/main/packages/utils):
    `pined.django.logging`, `pined.django.admin`, `pined.django.serializers`
    and `pined.django.utils`.

  What else changed in a module is in its package's changelog.

### Removed

- The `makemigrations` and `migrate` commands of `pined.django`, with
  `PydanticAwareAutodetector` behind them. Django's own commands do the same
  now.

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
- The `pydantic-field` extra needs pydantic 2.11.4 or later, down from 2.12.

### Removed

- The reference cycle check, `pined.django.E002`.

### Fixed

- `AlterPydantic` failed on every row of a field whose model is a `RootModel`
  over a union.
- `pined.django.E001` missed an aliased field in a model reached through a
  `type` alias.
- `PydanticField` takes a lazy translation string as `verbose_name` without a
  type checker complaining.
- A model holding a `Decimal` hashed differently on pydantic 2.12 and 2.13
  than on 2.14. The hash now leaves out the pattern those versions render, so
  on 2.12 or 2.13 the next `makemigrations` writes one `AlterPydantic` per such
  field, which leaves the data as it is.

## 0.1.0 — 2026-09-01

First release.
