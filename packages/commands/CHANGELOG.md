# Changelog

Before 0.3.0 this module shipped in `pined-django`: its history is in
[its changelog](https://github.com/pinecrew/pined-django/blob/main/meta/CHANGELOG.md).

What changed between releases, for whoever upgrades. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
`commands-*` tags.

## Unreleased

### Breaking changes

- `chain`, `create_admin` and `uptime` come with an app of their own,
  `"pined.django.commands"`, instead of `"pined.django"`. Put it in
  `INSTALLED_APPS` to keep them.
- The command modules moved with the app: `pined.django.management.commands.*`
  is now `pined.django.commands.management.commands.*` — for instance,
  `pined.django.management.commands.chain` is
  `pined.django.commands.management.commands.chain`. Code importing a command
  class, to subclass or call it, imports it from the new path.
- `DIRECTORY`, `get_runtime_dir` and `get_file_name` moved from
  `pined.django.management.commands.uptime` to `pined.django.commands.uptime`,
  not to the command's new module.

### Added

- `pined-django-commands`, a distribution of its own:
  `pined.django.commands`, the app, with nothing but Django to install.
  `pined-django` depends on it.
- `wait_for_db` command: waits until every database and cache answers, or the
  ones named, and with `--migrations` until every migration is applied.
  `--timeout` fails it instead of waiting forever.
- `pined.django.commands.uptime.get_uptime()`, the time since the `uptime`
  stamp as a `timedelta`, or `None` when nothing has stamped it. It only reads.
- `PINED["UPTIME_STAMP_PATH"]` names the `uptime` stamp file outright, for a
  deployment whose start-up sequence and workers run as different users.

### Changed

- `create_admin` accepts `-u/--username` for `USERNAME_FIELD`, whatever it is
  called, unless the model requires a field called `username` of its own.
