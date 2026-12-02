# pined-django-commands

*The management commands of [pined-django](https://github.com/pinecrew/pined-django).*

Commands a Django project runs on itself: in the entrypoint script that starts
a deployment, and in development, where its translations are kept in order.

## Installation

```bash
pip install pined-django-commands
```

```python
INSTALLED_APPS = [..., "pined.django.commands"]
```

The package pulls in Django, and [polib](https://pypi.org/project/polib/), which
`translate_check` reads the catalogs with.

Works on Python 3.12+ and [Django](https://www.djangoproject.com/) 5.2+.

## What's inside

`chain` runs commands in sequence — Django's own or the shell's — so a container
entrypoint is one line instead of a script:

```bash
python manage.py chain --manage 'migrate --noinput' --shell 'npm run build'
```

`wait_for_db` holds the sequence until every database and cache answers, so it
doesn't race the containers it depends on. `--migrations` waits for another
container's `migrate` too, for a worker that starts beside the application:

```bash
python manage.py wait_for_db --timeout 60
python manage.py wait_for_db --migrations
```

`create_admin` creates the superuser from flags instead of a prompt, so it can
run unattended. Its arguments come from your user model, custom or not:

```bash
python manage.py create_admin --username admin --password secret --email admin@example.com
```

`uptime` answers "how long has this deployment been up?" — which process uptime
cannot, since the application server recycles workers all day. Stamp once at
start-up, read it from anywhere afterwards:

```bash
python manage.py uptime -s      # at the top of the sequence
python manage.py uptime         # 4 days, 1:04:35.271442 — cheap enough for a healthcheck
```

A healthcheck view reads the same number without the command:

```python
from pined.django.commands.uptime import get_uptime

get_uptime()  # timedelta(days=4, seconds=3875), or None before the first stamp
```

Together, a whole start-up sequence. `--allow-failure` marks a step that is
allowed to fail — here, a warm-up nobody should be woken up over:

```bash
python manage.py chain \
    --manage 'wait_for_db --timeout 60' \
    --manage 'migrate --noinput' \
    --manage 'collectstatic --noinput' \
    --manage 'create_admin -u $ADMIN_USER -p $ADMIN_PASSWORD -e $ADMIN_EMAIL' \
    --shell 'curl -sf localhost:8000/warmup' --allow-failure \
    --manage 'uptime -s'
```

`create_admin` needs no `--allow-failure`: it already treats "that user exists"
as the ordinary outcome of a second deploy, and the flag would hide the failures
it does report.

For translations, `makemessages` is Django's own, configured from
`pyproject.toml` instead of a subclass, and `translate_check` checks the
catalogs it writes — in CI too, where `pined-translate-check` does the same
without Django set up:

```bash
python manage.py makemessages -a
pined-translate-check --fix
```

See [Translations](#translations).

## Usage

### `chain`

```bash
python manage.py chain --manage 'migrate --noinput' --shell 'npm run build' --allow-failure
```

Runs commands in order, `--manage` through Django's own dispatcher and `--shell`
through the shell. Each command sits in one quoted string, or the parser tries
to read its arguments as its own.

`--allow-failure` belongs to the command immediately before it, and lets the
chain outlive that command's failure; the traceback is printed and the chain
carries on. Without it the chain stops and the exit code is non-zero.

To reach an environment variable from a management command, write `$NAME` or
`${NAME}`: it is substituted from the environment. A variable that is not set is
an error and stops the chain — `--password $ADMIN_PASSWORD` becoming
`--password ''` is not something the command behind it can notice. Write
`${NAME:-fallback}` for a value to use when the variable is unset, and
`${NAME:-}` when the empty string is the one you meant. Shell commands get all
of this from the shell itself.

### `wait_for_db`

```bash
python manage.py wait_for_db
python manage.py wait_for_db --database default --cache default --timeout 60
python manage.py wait_for_db --migrations
```

Connects to every database in `DATABASES` and reads from every cache in
`CACHES`, retrying each until it answers. `--database` and `--cache` name the
aliases to check instead, each repeatable; naming one kind leaves the other at
its default.

`--migrations` also waits until no migration is left to apply, on the aliases
given after it, or on `default` when none is. It is for a process that starts
beside the one running `migrate` — a task worker, say — and must not touch
tables still being changed.

It waits forever unless `--timeout` gives the seconds to wait in all, after
which it fails with the last reason. `--interval` sets the pause between
attempts, one second by default. Only errors that waiting can fix are retried:
for a database, the ones Django wraps the driver's in; a missing driver or a
wrong `ENGINE` fails at once. System checks are skipped, since they may need the
database this is waiting for.

### `create_admin`

```bash
python manage.py create_admin --username admin --password secret --email admin@example.com
```

Arguments are derived from the user model — `USERNAME_FIELD`, `password` and
everything in `REQUIRED_FIELDS` — so a custom user model needs no configuration.
Each gets a short flag where its initial is free.

`-u/--username` always names `USERNAME_FIELD`, whatever the field is called, so
a start-up script survives a move to an email-keyed model. The exception is a
model that also requires a field called `username`: the flag is that field's.

Under `DEBUG` every argument has a default, keyed by field type, and the command
runs bare. Otherwise every argument is required.

"That user already exists" is reported and nothing else happens — the command
is built for a start-up sequence, which runs on every deploy and not only the
first. It is the one failure treated that way: anything else, an unmigrated
database above all, is raised, because a step that exits 0 without creating a
user tells the deployment it has an admin when it has none.

### `uptime`

```bash
python manage.py uptime -s      # stamp, at the top of the start-up sequence
python manage.py uptime         # 4 days, 1:04:35.271442
python manage.py uptime --filename
```

Process uptime answers the wrong question when gunicorn or uvicorn recycles
workers — a worker is routinely younger than the application. `uptime` stamps a
file and measures against its mtime instead.

The file is named after `DJANGO_SETTINGS_MODULE`, which every entry point
resolves alike, and lives in a directory that belongs to the user the
application runs as:

| | |
| --- | --- |
| systemd service | `$RUNTIME_DIRECTORY`, from `RuntimeDirectory=` in the unit |
| user session | `$XDG_RUNTIME_DIR` |
| container, and anything else | `/tmp/pined-django-<uid>` |
| macOS | `~/Library/Application Support` |
| Windows | `%LOCALAPPDATA%` |

Not a bare temp directory: `systemd-tmpfiles` empties `/tmp` on a timer — ten
days on a stock install — which resets the uptime of exactly the long-lived
application this exists to measure, and where anyone may create a name, anyone
may plant the stamp first. The command refuses a directory that is both
somebody else's and writable by all.

`PINED["UPTIME_STAMP_PATH"]` in the settings names the file outright, for a
deployment whose start-up sequence and workers run as different users — no
per-user directory can serve both. `--path` overrides even that, which a
`settings.configure()` setup needs, since that leaves no settings module to name
the file after. `PINED` holds the settings of every part of pined-django, each
under a key of its own.

`pined.django.commands.uptime.get_uptime(path=None)` returns the same number as a
`timedelta`, or `None` when nothing has stamped the file. It only reads: no file
or directory is created or checked.

## Translations

`makemessages` writes the gettext catalogs and `translate_check` checks them.
Both read one table, `[tool.pined-django.makemessages]`, from the first
`pyproject.toml` that has it, looking from the current directory upwards as
ruff does: a workspace root without the table does not hide the project under
it. The Django settings keep what the running application reads — `LOCALE_PATHS`
among them — and `pyproject.toml` the static configuration of tools that only
run in development, which is why this table is not under `PINED`.

```toml
[tool.pined-django.makemessages]
msgattrib-options = [
    "--sort-output", "--no-location", "--no-obsolete",
    "--clear-fuzzy", "--empty", "--clear-previous",
]
locale-paths-first = true
clean = true
extend-clutter = ["PO-Revision-Date", "Last-Translator"]
catalogs = ["locale", "mst/audit/locale"]

[tool.pined-django.makemessages.fail-on]
"*" = ["untranslated", "partial-plural", "fuzzy"]
en = []

[tool.pined-django.makemessages.domains.django]
extensions = ["py", "jinja"]
roots = ["tms", "mst"]

[tool.pined-django.makemessages.domains.djangojs]
extensions = ["js", "ts"]
roots = ["frontend"]
```

Without the table, and for every key it leaves out, `makemessages` is Django's
own; the command line always wins over the table. `makemessages` needs
gettext's tools, as Django's does; `translate_check` reads the catalogs itself
and needs none.

### `[tool.pined-django.makemessages]`

Every key is optional.

| Key | Value | Used by | |
| --- | --- | --- | --- |
| `xgettext-options` | strings | `makemessages` | Replaces Django's `xgettext_options`. |
| `msgmerge-options` | strings | `makemessages` | Replaces Django's `msgmerge_options`. |
| `msguniq-options` | strings | `makemessages` | Replaces Django's `msguniq_options`. |
| `msgattrib-options` | strings | `makemessages` | Replaces Django's `msgattrib_options`. |
| `no-obsolete` | bool | `makemessages` | `--no-obsolete` on every run. On by default when `msgattrib-options` is set, since Django runs `msgattrib` only under `--no-obsolete`. |
| `domains.<domain>.extensions` | strings | `makemessages` | What `-e` defaults to for `django` or `djangojs`; the leading dot is optional. |
| `domains.<domain>.roots` | paths | `makemessages` | The directories to look for messages in, instead of the whole current one. |
| `locale-paths-first` | bool | `makemessages` | A file goes to the `LOCALE_PATHS` entry whose parent holds it. |
| `clean` | bool | `makemessages` | Removes clutter from every catalog the run writes. |
| `clutter` | header names | both | Headers that are clutter; `POT-Creation-Date`, `Report-Msgid-Bugs-To` and `X-Generator` by default. |
| `extend-clutter` | header names | both | Added to `clutter`, or to the default. |
| `catalogs` | paths | `translate_check` | Where to look for catalogs when no roots are given. |
| `fail-on.<locale>`, `fail-on."*"` | findings | `translate_check` | Which findings for a translator fail the check. |

Paths are relative to the directory of the `pyproject.toml`, not to the current
one, so the table means the same wherever it is read from. An unknown key, a
value of the wrong type or an unknown finding in `fail-on` stops both commands
at start, naming the file and the key.

### `makemessages`

```bash
python manage.py makemessages -l ru_RU
python manage.py makemessages -a -d djangojs
```

The app's `makemessages` takes the place of Django's whatever the order of
`INSTALLED_APPS`. Every flag works as before, and the table fills in only what
the command line leaves out: `-e` beats `extensions`, and `--no-wrap` or
`--no-location` are added to the configured options. `no-obsolete` can only be
turned on, as Django has no flag to turn it off.

`roots` must be directories under the current directory: Django walks only
that, and a root that is not there stops the run rather than leaving out its
messages, which `no-obsolete` would then drop from the catalogs. Django
sends each file to the `locale` directory it came across on the way down, if
any. `locale-paths-first` sends a file under the parent of a `LOCALE_PATHS`
entry to the first such entry instead — for a project that keeps one catalog
for a whole directory of apps.

`clean` removes clutter from each catalog right after the run writes it — the
headers `msgmerge` rewrites every time, which only clutter the diff. What is
left for a translator is for `translate_check` to tell.

On Windows the `#:` references in the template are written with `/`, so a
catalog does not change with the system it was made on.

#### A new catalog's header is not `fuzzy`

Django makes a new catalog as a copy of the template, with its header marked
`fuzzy`. `msgattrib --clear-fuzzy --empty`, the usual way to drop gettext's
guesses, wipes such a header out whole, and the next run trips over a catalog
without a `charset`. This `makemessages` takes the `fuzzy` flag off the
template's header, and so off the copy. Without the table, this is the one
way the command differs from Django's, and only a template kept with
`--keep-pot` shows it.

#### A `makemessages` of your own

A project that needs a `makemessages` subclass of its own subclasses this one
rather than Django's:

```python
from pined.django.commands.management.commands import makemessages


class Command(makemessages.Command):
    msgmerge_options = ["-q", "--backup=none", "--no-fuzzy-matching", "--update"]
```

Class attributes it sets still apply wherever the table leaves them out. Its
app goes before `pined.django.commands` in `INSTALLED_APPS`: of two commands of
the same name, the one of the app listed first wins.

### `translate_check`

```bash
python manage.py translate_check
python manage.py translate_check --fix locale mst/audit/locale
pined-translate-check --fix
```

Checks every `.po` under the roots given, else under `catalogs`, else under the
current directory, never looking into `.venv`, `.git` or `node_modules`. By
default it only reports; `--fix` writes. `pined-translate-check`, installed with
the package, is the same without Django: it needs no settings module and no
gettext, so CI can check the catalogs in a job that never sets Django up.

| Finding | What it is | `--fix` |
| --- | --- | --- |
| unreadable | Not UTF-8, a byte order mark, or not a catalog at all. Django takes `.po` files only in UTF-8 and without the mark. The other catalogs are still checked. | |
| clutter | A header named in `clutter`. | Removes it; the rest stays byte for byte. A header it cannot take out (one of several written on a single line) stays, with a warning, and still fails the check. |
| header | No header entry, or one without `charset=`: gettext then reads the catalog as ASCII. This `makemessages` makes none such; one left from elsewhere is mended by hand. | |
| `untranslated` | A message with every form empty. | |
| `partial-plural` | A plural message with some of its forms empty or missing. gettext counts it as translated, and a user sees "5 orders" in English. | |
| `fuzzy` | A translation marked `fuzzy`, which `compilemessages` leaves out. | |

A placeholder that does not match its message, such as `%(nmae)s` for
`%(name)s`, is left to `compilemessages`, which checks it with gettext and
fails on it.

A line for every catalog with a finding, and nothing for the rest:

```
locale/ru_RU/LC_MESSAGES/django.po: clutter (POT-Creation-Date), untranslated: 2, fuzzy: 1
mst/audit/locale/ru_RU/LC_MESSAGES/django.po: header broken
vendor/locale/fr/LC_MESSAGES/django.po: unreadable (not UTF-8 at byte 87)
```

`-v` (`-v 2` for the command) also prints where every message behind the
counts is, as `path:line: finding`, at the first line of its entry.

There is no summary: the exit code is the verdict, the same for the script and
the command. It is 0 when nothing fails the check, 1 when something does, and 2
for a table that cannot be read, or bad arguments —
a root, given or from `catalogs`, that is neither a directory nor a `.po` file
among them, so that a typo does not pass for a clean tree.

#### `fail-on`

Clutter fails the check until `--fix` removes it, and an unreadable catalog
or a broken header until a person mends it. The three findings for a translator fail it as `fail-on`
says:

- `"*"` is for every locale without a key of its own; without `"*"` all three
  fail.
- A locale's key replaces `"*"` rather than adding to it: above, `en` is the
  source language, where nothing is left to translate: `en = []` leaves `en`
  to clutter and the header alone.
- A locale is named as the directory above `LC_MESSAGES` is, `ru_RU` and not
  `ru`. A catalog outside `<locale>/LC_MESSAGES` goes by `"*"`.
- A key for a locale with no catalog among those checked gets a warning: it is
  probably a typo.

## License

MIT. See [LICENSE](LICENSE).
