# Changelog

Before 0.3.0 this module shipped in `pined-django`: its history is in
[its changelog](https://github.com/pinecrew/pined-django/blob/main/meta/CHANGELOG.md).

What changed between releases, for whoever upgrades. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
`autodetector-*` tags.

## Unreleased

### Added

- `pined-django-autodetector`, a distribution of its own:
  `pined.django.autodetector`, the app, with nothing but Django to install.
  `pined-django` depends on it.
- Migration generators per field type, registered in the new
  `PINED["MIGRATION_GENERATORS"]` setting. A generator subclasses
  `pined.django.autodetector.MigrationGenerator` and returns the operations a
  field needs when it is created, altered or removed. Nothing is registered by
  default: a project with `PydanticField` must register its generator for
  `AlterPydantic` to be generated.

  ```python
  PINED = {
      "MIGRATION_GENERATORS": {
          "pined.django.db.models.PydanticField": "pined.django.db.pydantic_field.migrations.PydanticFieldGenerator",
      },
  }
  ```
- `manage.py check` reports a field type that needs a generator and has none
  (`pined.autodetector.E001`), a setting entry that does not import
  (`pined.autodetector.E002`), and a Django the generators cannot hook into
  (`pined.autodetector.E003`).
