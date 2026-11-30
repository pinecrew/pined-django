# pined-django-utils

*The small things of [pined-django](https://github.com/pinecrew/pined-django).*

Logger names worth grepping, control over related-field widgets in the admin, a
JSON encoder that keeps non-ASCII readable, and a way to dig through a payload
without a ladder of `try...except`.

## Installation

```bash
pip install pined-django-utils
```

Nothing goes into `INSTALLED_APPS`: these are modules, not an app. The package
pulls in nothing but Django. Pydantic is optional: `JSONEncoder` serializes its
models when it is installed.

Works on Python 3.12+ and [Django](https://www.djangoproject.com/) 5.2+.

## What's inside

### Logging

`Logger` is a drop-in `logging.Logger` that shows the fully qualified name of
the caller. One line in the settings module puts it behind every logger Django
builds:

```python
import logging

from pined.django.logging import Logger

logging.setLoggerClass(Logger)
```

The line goes after the settings are built and before Django reads them — the
bottom of the settings module. `django.setup()` configures logging before it
populates the apps, so a logger class installed any later never reaches the
loggers Django has already built.

`%(funcName)s` then resolves to `module.Class.method` rather than a bare
function name, which is the difference between a log line you can grep for and
one you have to go looking for:

```
INFO 2026-08-30 12:00:00 +0000 post                          order 41 accepted
INFO 2026-08-30 12:00:00 +0000 myapp.api.OrderView.post      order 41 accepted
```

Nothing else changes: no new format string, no call sites touched.

### Admin

Take the add/change/delete/view actions off a related field with
`hide_related_actions`:

```python
@admin.register(Book)
class BookAdmin(admin.ModelAdmin):
    def get_form(self, request, *args, **kwargs):
        form = super().get_form(request, *args, **kwargs)
        hide_related_actions(form.base_fields["author"])
        hide_related_actions(form.base_fields["genre"], can_view=True)
        return form
```

### Utilities

`Dig` takes a value out of a payload whose shape you don't control — or one you
would rather not wrap in `if...else` and `try...except` to reach. A path is
plain attribute and item access, walking dicts by key, sequences by index and
objects by attribute, in any combination. Think of it as a *Maybe* chain: once a
step doesn't resolve, the rest are skipped and `out` hands back the default:

```python
Dig(payload).data.items[0].name.out("")
Dig(payload).data.tags.map(", ".join).out()
Dig(payload).into(*"data.items.0.name".split(".")).out()
```

`JSONEncoder` is Django's own with two habits fixed: Pydantic models serialize
through `model_dump` instead of raising, and non-ASCII stays readable in the
database rather than becoming `\u0441`. `PydanticField` uses it already; a plain
`JSONField` is worth pointing at it too:

```python
from pined.django.serializers.json import JSONEncoder

notes = models.JSONField(encoder=JSONEncoder)
```

## Usage

### `pined.django.logging`

`Logger` fills `funcName` with `module.Class.method` rather than a bare function
name, so a format string needs nothing else to locate a call.

Install it at the bottom of the settings module. `django.setup()` configures
logging before it populates the apps, so a class installed any later never
reaches the loggers Django has already built:

```python
import logging

from pined.django.logging import Logger

# ...the settings, all of them...

logging.setLoggerClass(Logger)
```

### `pined.django.admin`

```python
hide_related_actions(field, *, can_view=False, can_add=False, can_change=False, can_delete=False)
```

Strips the related-model icons from a form field's widget. Call it from
`get_form` on a `ModelAdmin`, or `get_formset` on an `InlineModelAdmin`, with a
field out of `form.base_fields`. Each keyword left `False` hides that icon.

### `pined.django.serializers.json`

`JSONEncoder` is `DjangoJSONEncoder` with the escaping off and Pydantic models
serialized through `model_dump`. `PydanticField` uses it for encoding by
default. It is worth passing to a plain `JSONField` too, if only to keep
non-ASCII readable in the database.

Off rather than defaulted off: `json.dumps` fills in every parameter of its own
before handing them to `cls`, `ensure_ascii=True` among them, so an encoder that
merely defaulted the other way would be told to escape by every caller that
never mentioned it. This one does not answer to the keyword at all — escaping is
`json.dumps` without this `cls`.

### `pined.django.utils.nested`

```python
Dig(value)
```

A path into `value`. `.name` and `["name"]` both take one step: a dict by key, a
sequence by index (also written as a string, `"0"`), anything else by attribute.
Strings and bytes are never indexed. Every step returns a new `Dig`.

- `.into(*path)` takes the steps of a built path in turn. It has no default: a
  second argument is a second step.
- `.map(func)` applies `func` to the value reached so far. A call that raises
  counts as a step that doesn't resolve, and the exception is logged as a
  warning to `pined.django.dig`.
- `.out(default=None)` ends the path: the value, or `default` if a step
  didn't resolve. A `None` that is really there is returned as `None`.

A key named like a method of `Dig` (`into`, `map`, `out`), or a dunder, is
reached by item: `Dig(payload)["map"]`. A `Dig` cannot be iterated or tested
with `in`; dig it out first.

## License

MIT. See [LICENSE](LICENSE).
