# Changelog

Before 0.3.0 these modules shipped in `pined-django`: their history is in
[its changelog](https://github.com/pinecrew/pined-django/blob/main/meta/CHANGELOG.md).

What changed between releases, for whoever upgrades. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow the
`utils-*` tags.

## Unreleased

### Breaking changes

- `get_nested` is gone, replaced by `Dig`: `get_nested(obj, *path, default=d)`
  is `Dig(obj).into(*path).out(d)`.

### Added

- `pined-django-utils`, a distribution of its own: `pined.django.logging`,
  `pined.django.admin`, `pined.django.serializers.json` and
  `pined.django.utils.nested`, under the same import paths, with nothing but
  Django to install. `pined-django` depends on it.
- `pined.django.utils.nested.Dig`, a path into a payload written as attribute
  and item access: `Dig(payload).data.items[0].name.out("")`. Unlike
  `get_nested`, it indexes any sequence, not only lists, and transforms the
  value along the way with `.map(func)`. An exception `func` raises is logged
  to `pined.django.dig`.
