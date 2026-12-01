# pined-django

*The missing pieces of Django, for perfectionists with deadlines.*

[![CI](https://github.com/pinecrew/pined-django/actions/workflows/ci.yml/badge.svg)](https://github.com/pinecrew/pined-django/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/coverallsCoverage/github/pinecrew/pined-django)](https://coveralls.io/github/pinecrew/pined-django)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)

Django stays out of your way right up until it doesn't. Has your settings module
grown into a thousand untyped constants? Do you re-validate a `JSONField`'s
contents on every read? Has the start-up sequence become a pile of unrelated
commands, or a shell script nobody wants to touch? Does configuring logging
still give you a headache?

`pined-django` is the parts you were going to write anyway.

- **Settings that type-check.** Django's whole settings surface as models:
  composed per concern, read from the environment, validated before the first
  request.
- **Pydantic models in the database.** A field that gives back validated
  instances — and writes its own data migrations when the model changes shape.
- **Commands for start-up and translations.** Chain commands, wait for the
  database, create the superuser, measure uptime that outlives a worker;
  configure `makemessages` from `pyproject.toml` and check the catalogs with
  `translate_check`.
- **The small things.** Logger names worth grepping, control over related-field
  widgets, a JSON encoder that keeps non-ASCII readable.

Take one piece or all of them: each part is a distribution of its own, with its
own dependencies, under the same `pined.django` namespace.

## Packages

| Package | What it does | PyPI |
|---------|--------------|------|
| [pined-django-settings](packages/settings) | Settings as typed models, composed per concern and read from the environment; `change_admin_site` to order the admin index | [![PyPI](https://img.shields.io/pypi/v/pined-django-settings.svg)](https://pypi.org/project/pined-django-settings/) |
| [pined-django-pydantic-field](packages/pydantic-field) | `PydanticField`, a `JSONField` of validated Pydantic models, and `AlterPydantic`, the data migration it writes when the model changes shape | [![PyPI](https://img.shields.io/pypi/v/pined-django-pydantic-field.svg)](https://pypi.org/project/pined-django-pydantic-field/) |
| [pined-django-autodetector](packages/autodetector) | Migration generators per field type, run by Django's own `makemigrations` | [![PyPI](https://img.shields.io/pypi/v/pined-django-autodetector.svg)](https://pypi.org/project/pined-django-autodetector/) |
| [pined-django-commands](packages/commands) | `chain`, `wait_for_db`, `create_admin` and `uptime` for the start-up sequence; `makemessages` configured from `pyproject.toml`, and `translate_check` with its `pined-translate-check` script, for translations | [![PyPI](https://img.shields.io/pypi/v/pined-django-commands.svg)](https://pypi.org/project/pined-django-commands/) |
| [pined-django-utils](packages/utils) | `Logger`, `hide_related_actions`, the `JSONEncoder` and `Dig` | [![PyPI](https://img.shields.io/pypi/v/pined-django-utils.svg)](https://pypi.org/project/pined-django-utils/) |
| [pined-django](meta) | All five of the above, and nothing of its own | [![PyPI](https://img.shields.io/pypi/v/pined-django.svg)](https://pypi.org/project/pined-django/) |

Each package's README covers what it does and how to use it, and its
`CHANGELOG.md` what changed in it.

## Installation

Everything:

```bash
pip install pined-django
```

Or only the part you need, by its own name — it brings nothing it does not use:

```bash
pip install pined-django-settings
```

Two of the parts are apps. Add them when you install them:

```python
INSTALLED_APPS = [..., "pined.django.autodetector", "pined.django.commands"]
```

`"pined.django.autodetector"` writes the migrations a `PydanticField` needs,
`"pined.django.commands"` brings the management commands. The other parts are
modules, with nothing to install.

Works on Python 3.12+ and [Django](https://www.djangoproject.com/) 5.2+.

## Migrating from 0.2

In 0.3, `pined-django` became five distributions. The import paths of
`pined.django.logging`, `pined.django.admin`, `pined.django.settings`,
`pined.django.utils.nested`, `pined.django.db.models`,
`pined.django.db.migrations` and `pined.django.serializers.json` stayed, and so
did those already written into your migrations. What changed:

- **`"pined.django"` is no longer an app.** Put the apps of the parts in its
  place: `"pined.django.autodetector"` for the migration generators,
  `"pined.django.commands"` for `chain`, `create_admin` and `uptime`.
- **The command modules moved.** `pined.django.management.commands.*` is now
  `pined.django.commands.management.commands.*`.
- **A `PydanticField` needs its generator registered.** Without this line, a
  changed model gets no `AlterPydantic`, and `manage.py check` says so:

  ```python
  PINED = {
      "MIGRATION_GENERATORS": {
          "pined.django.db.models.PydanticField": "pined.django.db.pydantic_field.migrations.PydanticFieldGenerator",
      },
  }
  ```
- **No extras.** `pined-django[settings]` and `pined-django[pydantic-field]`
  are gone: `pined-django` installs every part. A project that wanted only one
  installs it by its own name — `pined-django-settings`,
  `pined-django-pydantic-field`.

### Uninstall first

The files under `pined/django/` move from `pined-django` to the new
distributions. An installer that puts in a new part first and then removes the
old `pined-django` by its record deletes the part's fresh files along with it —
and pip installs dependencies first. So remove the old package, then install
the new one:

```bash
pip uninstall pined-django
pip install pined-django

uv remove pined-django && uv add pined-django      # a project under uv
```

Upgraded without uninstalling, and an import of `pined.django.<part>` fails?
Reinstall the parts by force. `--no-deps` and `--reinstall-package` leave Django
and everything else alone; name only the parts you have:

```bash
pip install --force-reinstall --no-deps pined-django-autodetector pined-django-commands \
    pined-django-pydantic-field pined-django-settings pined-django-utils

uv sync --reinstall-package pined-django-autodetector --reinstall-package pined-django-commands \
    --reinstall-package pined-django-pydantic-field --reinstall-package pined-django-settings \
    --reinstall-package pined-django-utils                                    # a project under uv
uv pip install --reinstall --no-deps pined-django-autodetector pined-django-commands \
    pined-django-pydantic-field pined-django-settings pined-django-utils      # uv pip
```

The [changelog](meta/CHANGELOG.md) has the rest.

## License

MIT. See [LICENSE](LICENSE).
