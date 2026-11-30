# pined-django-autodetector

*The migration generators of [pined-django](https://github.com/pinecrew/pined-django).*

A field type that needs operations of its own whenever it changes — a data
migration, a re-encryption, a schema recorded beside the migrations — gets them
from Django's own `makemigrations`, placed among Django's operations for the
same field. No command of your own to run, and no autodetector to subclass.

## Installation

```bash
pip install pined-django-autodetector
```

```python
INSTALLED_APPS = [..., "pined.django.autodetector"]
```

The package pulls in nothing but Django.

Works on Python 3.12+ and [Django](https://www.djangoproject.com/) 5.2+.

## Usage

### `pined.django.autodetector`

Django's migration autodetector writes operations only for what a field's
`deconstruct()` says, and has no public way to add operations of one's own. Once
`"pined.django.autodetector"` is in `INSTALLED_APPS`, the autodetector also hands
every field of a registered type to that type's generator. It is Django's own autodetector
that does this, wrapped when the app is ready, so `makemigrations`, `migrate`,
any command or autodetector a third-party app brings, and a test that builds an
autodetector by hand all see the same operations.

Generators are registered per field type, in the settings:

```python
PINED = {
    "MIGRATION_GENERATORS": {
        "pined.django.db.models.PydanticField": "pined.django.db.pydantic_field.migrations.PydanticFieldGenerator",
        "myapp.fields.EncryptedField": "myapp.migration_generators.EncryptedGenerator",
        # a subclass that goes without its parent's generator
        "myapp.fields.PlainEncryptedField": None,
    },
}
```

Nothing is registered but what the setting lists. `PydanticField` gets the
generator that writes `AlterPydantic` from the first entry above, and a project
using it has to have that entry. A field type is served by the generator of the
closest registered class in its MRO, so a subclass of `PydanticField` needs no
entry of its own.

`PINED` holds the settings of every part of pined-django, each under a key of
its own, so the generators share it with the rest.

A generator subclasses `MigrationGenerator`, and returns the operations to add
from any of three methods:

```python
from pined.django.autodetector import FieldContext, MigrationGenerator


class EncryptedGenerator(MigrationGenerator):
    # a new field: on a new model, added, or changed into this type
    def created(self, context: FieldContext, field):
        return [Encrypt(context.model_name, context.field_name)]

    # a field on both sides of the run, changed or not, renamed or not
    def altered(self, context: FieldContext, old, new):
        if old.key_id == new.key_id:
            return []
        return [Reencrypt(context.model_name, context.field_name, old.key_id, new.key_id)]

    # a field going away: removed, deleted with its model, or changed into another type
    def removed(self, context: FieldContext, field):
        return [Decrypt(context.model_name, context.field_name)]
```

Operations land in the field's app and are ordered by Django's own sort, with
dependencies on Django's operations for the same field. From `created`: after
the `CreateModel`, `AddField` or `AlterField` that brings the field in. From
`altered`: after the field's `AlterField` and `RenameField`, if any. From
`removed`: before the `RemoveField`, `DeleteModel` or `AlterField` that takes
the field away, while its data is still there. All of them come after a
`RenameModel` of the field's model, and the operations of one call keep their
order.

`context` carries the app label, the model and field names in force where the
operations land, the names before the run — they differ for a rename — the
questioner, and `dry_run`, which is true for any run but a `makemigrations` that
writes files. One generator instance serves a whole run.

`manage.py check` reports three things here:

- `pined.autodetector.E001`: a field type sets
  `requires_migration_generator = True`, and nothing is registered for it.
  `PydanticField` does; an entry of `None` is an answer too.
- `pined.autodetector.E002`: an entry of the setting does not import.
- `pined.autodetector.E003`: generators are registered, but this version of
  Django no longer has one of the private methods the wraps go on.

## License

MIT. See [LICENSE](LICENSE).
