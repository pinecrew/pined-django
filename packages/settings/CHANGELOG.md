# Changelog

Before 0.3.0 this module shipped in `pined-django`: its history is in
[its changelog](https://github.com/pinecrew/pined-django/blob/main/meta/CHANGELOG.md).

What changed between releases, for whoever upgrades. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
`settings-*` tags.

## Unreleased

### Added

- `pined-django-settings`, a distribution of its own: `pined.django.settings`,
  under the same import paths. Pydantic, pydantic-settings and dj-database-url
  are its own dependencies, so there is no extra to ask for. `pined-django`
  depends on it.
- `Logging.log_handlers` declares handlers other than files, and a
  `log_files` or `root_log_file` value may be a list of files and handler
  names, so one logger writes to several places. `logs_root` is only needed
  for relative files: logging to handlers alone, or to absolute paths, builds
  `LOGGING` without it.
- `pined.django.settings.contrib.django_rq`: `RQ_QUEUES`, the `RQ` dict and the
  `RQ_*` settings of django-rq.

### Fixed

- Loggers sharing a file in `Logging.log_files` share one handler. Each used
  to get its own, and at rollover the second deleted what the first rotated.
  File handlers are now named `file:<path>` (`Logging.handler_name`) instead
  of `<logger>_file`.
