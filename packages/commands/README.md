# pined-django-commands

*The management commands of [pined-django](https://github.com/pinecrew/pined-django).*

Four commands for the part of a deployment that lives outside Django: the
entrypoint script.

## Installation

```bash
pip install pined-django-commands
```

```python
INSTALLED_APPS = [..., "pined.django.commands"]
```

The package pulls in nothing but Django.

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

## License

MIT. See [LICENSE](LICENSE).
