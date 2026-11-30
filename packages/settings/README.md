# pined-django-settings

*The settings of [pined-django](https://github.com/pinecrew/pined-django).*

Django's whole settings surface as typed models: composed per concern, read
from the environment, validated before the first request.

## Installation

```bash
pip install pined-django-settings
```

Nothing goes into `INSTALLED_APPS`: these are modules, not an app. Besides
Django, the package pulls in pydantic, pydantic-settings and dj-database-url.

Works on Python 3.12+ and [Django](https://www.djangoproject.com/) 5.2+.

## What's inside

### Settings

A settings module, composed from the concerns your project actually varies:

```python
import pathlib

from pined.django.settings import components, configure, mixins

BASE_DIR = pathlib.Path(__file__).resolve().parent


class General(mixins.General):
    secret_key: str = "django-insecure-example"
    root_urlconf: str = "myproject.urls"
    time_zone: str = "Etc/UTC"


class Apps(mixins.Apps):
    installed_apps: list[str] = [*mixins.Apps.CONTRIB_APPS, "myapp"]
    middleware: list[str] = [*mixins.Apps.CONTRIB_MIDDLEWARE]


class Database(mixins.Database):
    databases: components.Databases = components.Databases(
        default=components.Database(url=f"sqlite:///{BASE_DIR / 'db.sqlite3'}"),
    )


class Templates(mixins.Templates):
    templates: list[components.TemplateEngine] = [mixins.Templates.DJANGO_ENGINE]


configure(General, Apps, Database, Templates, env_prefix="MYPROJECT_")
```

That is a complete settings module. `SECRET_KEY`, `DATABASES`, `TEMPLATES` and
the rest land in it upper-cased, and the environment wins over every default:

```bash
export MYPROJECT_SECRET_KEY="the real one"
export MYPROJECT_DATABASES__DEFAULT__URL="postgres://user:pw@db:5432/app"
export MYPROJECT_DEBUG=false
```

The prefix keeps the project's own variables apart from everything else sharing
the deployment's environment.

#### Unset means unset

The one place this departs from a plain settings module. A settings file that
reads its own environment:

```python
X_FRAME_OPTIONS = os.environ.get("X_FRAME_OPTIONS")
```

With the variable unset that writes `None`, and Django's own `"DENY"` is gone.
Libraries lose their defaults the same way — they look their settings up with
`getattr(settings, name, default)`, and the `None` sitting in the module is
handed back instead.

As a model, a field left at `UNSET` is never written at all:

```python
from pined.django.settings import UNSET, Unset, mixins


class Security(mixins.Security):
    x_frame_options: Unset[str] = UNSET     # absent, so Django's default DENY stands
```

`MYPROJECT_X_FRAME_OPTIONS=SAMEORIGIN` sets it. Nothing else touches it.

`UNSET` rather than `None` because the two are different answers, and a settings
model needs to give both. It is a sentinel object reached by identity — nothing
validates into it, so a stray `MYPROJECT_SECRET_KEY=1` is an error rather than a
setting quietly going missing. `None` is a value in its own right — a cookie with no
`SameSite`, a file mode Django shouldn't force — so a field written as `None`
reaches Django as `None`:

```python
class Session(mixins.Session):
    session_cookie_samesite: Unset[str | None] = None   # SESSION_COOKIE_SAMESITE = None
```

Which is also why the mixins carry no values of their own. A field declared
`= "Lax"` because that is what Django's default happens to be today would go on
writing `"Lax"` into every project long after Django had moved on — the very
thing this section is about.

|                       | Constants in a module      | `pined.django.settings`                                 |
| --------------------- | -------------------------- | ------------------------------------------------------- |
| Bad value             | breaks when the code runs  | breaks at start-up                                      |
| Environment           | `os.environ` and hand-cast | typed, nested, `.env`                                   |
| Unset vs `None`       | the same thing             | different things                                        |
| Reuse across projects | copy the file              | import a mixin                                          |
| Misspelled name       | a stray global, ignored    | a stray setting, ignored — but the editor completes the real ones |
| Cost                  | none                       | a dependency, and a layer between you and Django's docs |

### Admin

Order the index the way the business reads it, not alphabetically:

```python
change_admin_site({
    "shop": ("Order", "Customer", "Product"),
    "cms": ("Page", "Menu"),
})
```

## Usage

### `pined.django.settings`

#### Composing a module

`configure(*parts, **model_config)` builds the settings class out of `parts`,
reads the environment over their defaults, and fills the calling module. Parts
are in precedence order — the first one wins a clash. The keyword arguments are
[`SettingsConfigDict`](https://docs.pydantic.dev/latest/api/pydantic_settings/)
keys.

It belongs at the top level of a settings module, and raises anywhere else —
there is no module in a function to fill, and the frame it would reach for there
holds the caller's own variables. `build_settings(*parts, **model_config)` is the
same assembly with nothing written anywhere, which is what a test or a script
that only means to look at the settings wants:

```python
from pined.django.settings import build_settings

settings = build_settings(General, Database, env_file=None)
assert settings.databases.default.url.startswith("postgres://")
```

```python
configure(General, Apps, Database, env_prefix="MYPROJECT_", env_file=".env.local")
```

Settings of the project's own, and checks across them, go in a part like
everything else. Extend the part holding the fields the check needs, and pass
it in place of that part — here `General` from the example above:

```python
import pydantic


class Reporting(General):
    sentry_dsn: Unset[str] = UNSET      # lands as SENTRY_DSN

    @pydantic.model_validator(mode="after")
    def no_debug_where_reported(self) -> "Reporting":
        if self.debug and self.sentry_dsn:
            msg = "DEBUG must be off wherever Sentry is configured"
            raise ValueError(msg)
        return self


configure(Reporting, Apps, Database, Templates, env_prefix="MYPROJECT_")
```

Cross-field checks are worth the trouble: they run before the first request,
so a misconfigured deployment fails at start-up rather than in production.

`configure` is the only thing that fills a module, so it belongs at the bottom
of `settings.py`. It returns the settings as well, which is what tests want —
instantiating a class built by hand fills nothing.

#### The mixins

| Mixin       | Covers                                                                    |
|-------------|---------------------------------------------------------------------------|
| `General`   | `DEBUG`, `SECRET_KEY`, `ALLOWED_HOSTS`, URLconf, WSGI / ASGI, `TIME_ZONE` |
| `Apps`      | `INSTALLED_APPS`, `MIDDLEWARE`                                            |
| `Database`  | `DATABASES`, routers, `DEFAULT_AUTO_FIELD`                                |
| `Auth`      | user model, backends, password validators, login URLs                     |
| `Session`   | the session backend and its cookie                                        |
| `Csrf`      | CSRF protection and its cookie                                            |
| `Security`  | `SecurityMiddleware` headers, SSL, proxy headers                          |
| `Email`     | `MAILERS`, the mail backend and the addresses Django sends from           |
| `Templates` | `TEMPLATES`, `FORM_RENDERER`                                              |
| `Static`    | static and media files, `STORAGES`                                        |
| `Uploads`   | limits and permissions for incoming files                                 |
| `I18n`      | languages and the locale cookie                                           |
| `Formats`   | how dates and numbers are rendered and parsed                             |
| `Cache`     | `CACHES` and the caching middleware                                       |
| `Logging`   | `LOGGING`, assembled from parts                                           |
| `Messages`  | `django.contrib.messages`                                                 |
| `Tasks`     | `TASKS` (new in Django 6.0)                                               |
| `Testing`   | the test runner and what it loads                                         |

Together they cover every setting in Django's `global_settings`, plus the ones
that have no default there at all — `ROOT_URLCONF`, `ASGI_APPLICATION`,
`SITE_ID`, `MESSAGE_LEVEL`, `MESSAGE_TAGS`, `EMAIL_FILE_PATH` and `MAILERS`,
which stay absent unless set.

Take only what the project varies. A mixin passed to `configure` unchanged still
leaves its settings open to the environment, which is often reason enough to
include one.

Order-sensitive lists come as class attributes to splat rather than defaults to
override, so a project inserts into the middle of them:

```python
installed_apps: list[str] = [*mixins.Apps.CONTRIB_APPS, "myapp"]
```

Constants `Apps.CONTRIB_APPS`, `Apps.CONTRIB_MIDDLEWARE`,
`Auth.PASSWORD_VALIDATORS`, `Templates.DJANGO_ENGINE` and
`Templates.CONTEXT_PROCESSORS` are what `startproject` would have written into
the corresponding parameters. `DJANGO_ENGINE` takes a
`.model_copy(update={"dirs": [...]})` where an entry needs one key changed.

They are plain tuples with no logic behind them, so splatting one gives you
Django's order and nothing else. Reordering Django's own entries means writing
the list out in full.

#### Components

Settings with structure get a model instead of a raw dict:

| Component           | One entry of                       |
|---------------------|------------------------------------|
| `Database`          | a connection, parsed from a URL    |
| `Databases`         | `DATABASES`; `default` is required |
| `TemplateEngine`    | `TEMPLATES`                        |
| `PasswordValidator` | `AUTH_PASSWORD_VALIDATORS`         |
| `Cache`             | `CACHES`                           |
| `Storage`           | `STORAGES`                         |
| `Mailer`            | `MAILERS` (new in Django 6.1)      |
| `TaskBackend`       | `TASKS` (new in Django 6.0)        |

`Database` hands its URL to
[`dj-database-url`](https://github.com/jazzband/dj-database-url), which is
where the syntax comes from.

Django 6.1 added `MAILERS` to replace the `EMAIL_*` backend settings, which
Django 7.0 removes. `Mailer` is one entry of it — one per sender, and `options`
takes the backend's own keys, which for smtp are the settings it supersedes,
lower-cased and unprefixed:

```python
class Email(mixins.Email):
    mailers: dict[str, components.Mailer] = {
        "default": components.Mailer(
            backend="django.core.mail.backends.smtp.EmailBackend",
            options={"host": "smtp.example.net", "use_tls": True},
        ),
        "newsletters": components.Mailer(
            backend="django.core.mail.backends.console.EmailBackend",
        ),
    }
    default_from_email: str = "noreply@example.net"
```

```python
class Cache(mixins.Cache):
    caches: dict[str, components.Cache] = {
        "default": components.Cache(
            backend="django.core.cache.backends.redis.RedisCache",
            location="redis://127.0.0.1:6379",
        ),
    }
```

For a block of your own — a third-party library's dict, or a project's own
settings — subclass `DjangoModel`, which upper-cases its keys and drops what is
unset. It becomes a setting through a part of its own, and a part is any model
built on `DropUnset`:

```python
from pydantic import BaseModel

from pined.django.settings import UNSET, DjangoModel, DropUnset, Unset


class Payments(DjangoModel):
    api_key: str
    currency: str = "EUR"
    timeout: Unset[float] = UNSET           # absent from PAYMENTS unless set


class Billing(DropUnset, BaseModel):
    payments: Payments = Payments(api_key="")   # lands as PAYMENTS
    invoice_prefix: Unset[str] = UNSET          # lands as INVOICE_PREFIX


configure(General, Apps, Database, Billing, env_prefix="MYPROJECT_")
```

`MYPROJECT_PAYMENTS__API_KEY` reaches into it like any other component.

#### Environment

`pined.django.settings` inherits pydantic-settings' resolution, configured with an
`env_nested_delimiter` of `__` and `.env` as the `env_file`. Set `env_prefix`
per project.

```bash
MYPROJECT_ALLOWED_HOSTS='["app.example.com"]'      # JSON for lists and dicts
MYPROJECT_DATABASES__DEFAULT__CONN_MAX_AGE=600     # __ reaches into a component
```

Unknown variables under the prefix are ignored, so an environment shared with
other services is safe to read.

#### Keeping a `None`

Nothing to arrange: `UNSET` is the absent one, so `None` is free to be a value.
Declare the field as nullable and write it down.

```python
class Session(mixins.Session):
    session_cookie_samesite: Unset[str | None] = None
```

The settings where this comes up are `SESSION_COOKIE_SAMESITE`,
`CSRF_COOKIE_SAMESITE`, `SECURE_REFERRER_POLICY`,
`SECURE_CROSS_ORIGIN_OPENER_POLICY`, `FILE_UPLOAD_PERMISSIONS` and REST
framework's `UNAUTHENTICATED_USER` — all declared `Unset[T | None]`, all left at
`UNSET` until a project says otherwise.


#### Logging

`mixins.Logging` builds the whole `dictConfig` from the parts projects vary.
`log_files` sends each logger to a file, and the logger writes there and nowhere
else. A relative file sits under `logs_root`:

```python
class Logging(mixins.Logging):
    logs_root: pathlib.Path = BASE_DIR / "logs"
    log_level: mixins.LogLevel = "INFO"
    log_files: dict[str, str] = {"myapp.web": "web.log", "myapp.api": "api.log"}
    root_log_file: str = "myproject.log"
    ignored_loggers: list[str] = ["PIL"]        # handed a NullHandler
```

Every file gets one rotating handler, named `file:<path>`, however many loggers
write to it — two handlers on one file would both rotate it, and the second
would delete what the first rotated. So a third-party logger can share a file
with yours: `{"myapp.actions": "actions.log", "audit": "actions.log"}`.

A logger can also write to several places. A list mixes files with handlers
declared in `log_handlers`, which take the shared formatter and level unless
they set their own; a name found in `log_handlers` is that handler, anything
else is a file. `root_log_file` takes the same:

```python
class Logging(mixins.Logging):
    log_handlers: dict[str, dict[str, Any]] = {"console": {"class": "logging.StreamHandler"}}
    log_files: dict[str, str | list[str]] = {"myapp.api": ["api.log", "console"]}
    root_log_file: str | list[str] = ["myproject.log", "console"]
```

`handler_class` and `handler_options` choose the file handler and its keys
(`TimedRotatingFileHandler` at midnight, keeping ten, by default); `log_format`
and `log_datefmt` set the single formatter.

`logs_root` is only needed for relative files: console- or Sentry-only logging
does without it, and so does an absolute path. With no logging field set, there
is no `LOGGING` at all, leaving Django's own configuration alone.

The directory is created when the config is built, since `dictConfig` opens
every file as it goes.

One handler per file holds within a process, not across them. Under gunicorn or
uvicorn with several workers, each worker has its own handler on the same file,
each rolls it over at midnight, and the last one deletes what the others
rotated. Python's rotating handlers are not built for that, so pick one that is:

- A handler that locks around rollover, such as
  [`concurrent-log-handler`](https://github.com/Preston-Landers/concurrent-log-handler).
  It takes the same keys as the default, so only the class changes:
  `handler_class = "concurrent_log_handler.ConcurrentTimedRotatingFileHandler"`.
- `logging.handlers.WatchedFileHandler`, with `logrotate` rotating the files
  outside the application. It takes none of the default keys, so set
  `handler_options = {}` with it.
- No files: a `StreamHandler` in `log_handlers` for a container runtime to
  collect, or a `SysLogHandler` for the host's syslog to write and rotate.

#### Third-party stubs

`pined.django.settings.contrib` holds settings models for libraries projects
often carry: [`axes`](https://github.com/jazzband/django-axes),
[`debug_toolbar`](https://github.com/jazzband/django-debug-toolbar),
[`django_rq`](https://github.com/rq/django-rq),
[`easyaudit`](https://github.com/soynatan/django-easy-audit),
[`rest_framework`](https://www.django-rest-framework.org/) and
[`unfold`](https://github.com/unfoldadmin/django-unfold). Field names follow
each library's own defaults, values stay unset, and no stub imports the library
it describes — so it costs nothing until that library arrives.

```python
from pined.django.settings.contrib.debug_toolbar import DebugToolbar, DebugToolbarSettings, get_debug
from pined.django.settings.contrib.rest_framework import RestFramework, RestFrameworkSettings


class ThirdParty(DebugToolbarSettings, RestFrameworkSettings):
    debug_toolbar_config: DebugToolbar = DebugToolbar(show_toolbar_callback=get_debug)
    rest_framework: RestFramework = RestFramework(
        page_size=25,
        default_permission_classes=["rest_framework.permissions.IsAuthenticated"],
    )
```

Import the classes, not the module: a field has to be named after the setting it
becomes, so `unfold: unfold.Unfold` would rebind the module name before the
annotation is read.

`RQQueue` is one entry of `RQ_QUEUES`, with `url` validated as a Redis DSN.
`ASYNC` is spelled `is_async`, since `async` is a keyword. With redis-py 8, a
queue given by `url` speaks RESP3 and tries `CLIENT MAINT_NOTIFICATIONS`, which
some servers and proxies refuse; `django_rq` passes no client options along with
a URL, so the fix goes in the URL itself: `redis://host:6379/0?protocol=2`.

```python
from pined.django.settings.contrib.django_rq import RQQueue, RQSettings


class Queues(RQSettings):
    rq_queues: dict[str, RQQueue] = {"default": RQQueue(url="redis://localhost:6379/0", default_timeout=3600)}
```

`get_debug` is the toolbar's `show_toolbar_callback`, asking for `is_staff` once
`DEBUG` is off, so the toolbar stays reachable in staging without opening it to
the world.

### `pined.django.settings.admin`

```python
change_admin_site(admin_app_order: dict[str, Sequence[str]])
```

Orders the apps and models on the admin index. Apps are named by `label`, models
by class name. Whatever is left out keeps its default order, after everything
named. The app currently being viewed is moved to the top.

Call it after the settings exist — the bottom of the settings module.

```python
from pined.django.settings.admin import change_admin_site

configure(General, Apps, Database)
change_admin_site({"media": ("Artist", "Album", "Song"), "books": ("Author", "Book")})
```

## License

MIT. See [LICENSE](LICENSE).
