# Contributing

How to work on `pined-django`, and how its packages get out. The READMEs are
the documentation — the [root one](README.md) of the whole, and each package's
of that package, which is also what PyPI renders for it — so none of this
belongs there.

## Setup

The repository is a [uv workspace](https://docs.astral.sh/uv/concepts/projects/workspaces/):
five packages under `packages/`, and `meta/`, which is `pined-django` itself —
a distribution with no modules that depends on all five. The root is not a
package at all; it holds the tools and their configuration.

```bash
uv sync --all-packages --all-groups
uv run poe lint         # ruff format --check, ruff check, pyrefly, the LICENSE copies — what CI runs
uv run poe fix          # ruff format + ruff check --fix
uv run poe test         # every package's tests, one pytest each
uv run poe test utils   # one package's, by its directory under packages/
uv run poe cov          # the same, with coverage against each package's `fail_under`
uv run poe wheels       # builds every wheel and checks them for namespace leaks
```

`--all-packages` is what installs the members: without it uv syncs the root
alone, which is its `dev` group and none of the packages. `--all-groups` brings
the members' own `test` groups along with the root's `dev`.

`lint` reports and writes nothing; `fix` writes and reports nothing. They were
one task with a `--check` flag, which meant the checking half ran `--fix-only`
and so exited 0 whatever it found.

One pytest run is one package, from that package's directory: its
`pyproject.toml` is where its pytest and coverage configuration are, and every
package has a `tests` of its own, which two in one process would have collide.
The code under test comes from the installed distribution, not from `src/` on
the path.

`pined`, `pined.django` and `pined.django.db` are namespace packages, shared by
every distribution that has modules under them, and none of them may ever get
an `__init__.py`: one such file in one wheel shadows every other wheel's
modules. `poe wheels` fails on one, and so does CI. For the same reason each
distribution ships its `py.typed` in a directory only it owns — two wheels
writing the same path is the other thing `poe wheels` fails on.

`pined.django.db` is where field types live, each one a distribution of its own
with a subpackage of its own, `pined.django.db.<field>`, and its `py.typed`
there. A new field puts the path it is written into migrations under — its
`__module__` — inside that subpackage from its first release: that path never
changes afterwards, because changing it is an `AlterField` on every such field
in every project. It does not go into `pined.django.db.models` or
`pined.django.db.migrations`. Those belong to pydantic-field and exist for the
paths already written into migrations, and a module every field shared would
need an owner that depends on all of them.

A new member has to be named by hand: in the root `pyproject.toml`, in ruff's
`namespace-packages` and in pyrefly's `search-path`; in `meta/pyproject.toml`,
as a dependency and as a workspace entry in its `[tool.uv.sources]`; and, when
it depends on siblings, in the `[tool.uv.sources]` of its own `pyproject.toml`.
The rest of the configuration finds it by its directory. One under `packages/`
needs a test from its first commit: `poe test` runs pytest in every directory
there, and a pytest that collects nothing fails.

Pyrefly runs on the `strict` preset over each package's `src` and over
`packages/settings/examples`, not over the tests: those poke at private django
APIs and pass deliberately wrong arguments, and every one of those needs a
suppression that repeats what the test's own name already says. Three of
strict's error kinds are off, each with its reason in `[tool.pyrefly.errors]` —
a settings part narrowing a field it inherited is how the library is used,
`*args`/`**kwargs` are the same call ruff declines to annotate through
`ANN002`/`ANN003`, and `implicit-any-lambda` fires on every lambda there is
rather than on any particular one.

What is left carries a `# pyrefly: ignore[rule]` and a reason: a descriptor
that reads back as a method, a stub missing a method every user model has, a
union built at runtime out of forward-reference names. There are four; a fifth
wants the same treatment, or a fix. The private django API the migration
generators hook into is reached through `cast("Any", ...)` and `setattr`
instead, with the reason beside each.

`packages/settings/examples/` is a settings module that runs:

```bash
cd packages/settings
DJANGO_SETTINGS_MODULE=examples.settings uv run python -m django check
```

`packages/pydantic-field/tests/testapp/` is a django app whose migration chain
walks a `PydanticField` through five versions of its pydantic model, one
`AlterPydantic` feature per migration. Each schema the chain references is
committed beside it in `_pydantic_schemas.json`, and the shapes those hashes
stand for are kept as classes in `testapp/schema_history.py` — a pydantic
release that changes `model_json_schema()` fails there, with the fix being to
regenerate both. The migrations are fixtures, not output: they hold the import
paths every user's migrations hold, and are never regenerated to make a test
pass.

The local environment has pydantic in it — settings and pydantic-field both
bring it — so the packages that must work without it are only ever tested
without it in CI. See [the CI matrix](#the-ci-matrix).

The `makemessages` tests of `commands` need gettext — `xgettext`, `msgmerge`
and `msgattrib` on the `PATH`, from the `gettext` package of any system — and
fail without it rather than skip: a skip would hide exactly what the package
promises to do with those tools. CI installs it for them.

## Releasing

Each package is released on its own, by a tag of its own:
`<directory>-<version>`, where the directory is the package's under
`packages/`, or `meta` for `pined-django`. Name the version and date over the
top entry of the package's `CHANGELOG.md`, then push the tag:

```bash
git tag utils-0.3.0 && git push origin utils-0.3.0
```

The tag is the version, and nothing in the repository repeats it: `version` is
`dynamic`, and `hatch-vcs` reads it out of git at build time — each package
only out of its own tags, through the `--match '<directory>-*'` in its
`git_describe_command`. Without it, `git describe` settles on whichever
sibling was tagged last, and `tag-pattern` then turns that tag down.

The version starts with a digit — `utils-0.3.0`, never `utils-v0.3.0` — and is
written the way the files will be named: `utils-0.3.0rc1`, not
`utils-0.3.0-rc1`. The workflow checks the built files against the tag, and a
version PEP 440 normalized into something else stops it before the upload.

A package requires a sibling as `>=X.Y.Z,<B`, where `B` is the next version
allowed to break it: `0.(Y+1)` before 1.0, `X+1` after it. So
`pined-django-utils>=0.3.0,<0.4`, and `>=1.2.0,<2` once utils is past 1.0.
The floor is the oldest release the code works with — raise it when the code
starts using something newer. The cap is what lets a sibling break its API
without breaking every release already installed: a breaking change goes out
as a new minor version (a new major one after 1.0), and the packages
depending on it follow with a release that moves their cap. `poe lint` checks
every requirement between siblings against this shape, with
`affected.py --check-pins`: CI installs siblings from the tree with an
override, which ignores their ranges, so nothing else would notice.

The order matters when siblings are released together. PyPI is where an
install will look for a sibling, so a package goes out after the ones it
depends on: utils and autodetector before pydantic-field, and all five before
meta. In the other order the package would be uninstallable until the rest
caught up — or, for meta, `pip install -U pined-django` would quietly stay on
the last release that resolves. The release workflow refuses it: see below.

So each tag is pushed on its own, `git push origin <tag>`, and the next one
only once the release workflow of the previous has published. Never push them
all at once: GitHub creates no push events at all when more than three tags
are pushed together, and runs started side by side could publish a package
before the siblings it requires.

A build that cannot see its tag produces a development version
(`0.1.dev38+g9c4a7ad`) instead of failing, which is what a local `uv build`
gets and is exactly right there. In the release workflow it would be a silent
mispublish, so the job checks out with `fetch-depth: 0` — a shallow clone
carries no tags — and refuses to upload anything whose version carries `dev` or
a `+local` part.

`release.yml` runs on every tag matching `*-*`, and its first job maps the
prefix to a package — matched against the packages' directories, longest
first, rather than split at the first `-`, which is what lets
`pydantic-field-0.3.0` through. A prefix that is no package's fails there,
before anything is built. The mapping is a mode of the CI script,
and can be asked directly:

```bash
python .github/scripts/affected.py --tag pydantic-field-0.3.0
```

Nothing is uploaded until two things have passed on that exact tag:

- `test`: `lint`, and every cell of the package's tests and of the tests of
  every package depending on it — `release.yml` calls `ci.yml` with the
  package and `dependents: true`. A release that keeps its minor version
  claims the packages depending on it still work, and their tests are what
  checks the claim. Releasing utils runs utils and pydantic-field, and builds
  meta; releasing commands, settings or pydantic-field adds only meta's wheel.
- `pypi`: the wheel built from the tag, installed with every sibling it
  requires from PyPI, each at the lowest version its range allows, and the
  package's tests run against that (meta, which has none, is imported). A
  sibling that has not been released yet fails the install, and a floor older
  than the code needs fails the tests. A sibling published a minute earlier
  may not be on the index yet; re-run the job.

Which also means a tag pushed at a commit that fails CI publishes nothing, and
says why.

The `v*` tags are `pined-django` before 0.3.0, when it was one distribution;
`meta-*` continues them.

## PyPI trusted publishing

The upload authenticates as the workflow itself, so there is no token in the
repository and nothing to rotate. It needs a publisher configured on PyPI for
every distribution:

- **Owner** `pinecrew`, **repository** `pined-django`, **workflow**
  `release.yml`, **environment** left empty.
- `pined-django` has one already. The five others —
  `pined-django-autodetector`, `pined-django-commands`, `pined-django-utils`,
  `pined-django-settings`, `pined-django-pydantic-field` — need one each,
  added as a *pending publisher* before their first release: PyPI accepts one
  for a project that has never been uploaded, and that is what authorizes the
  first upload.

If you set an environment name on PyPI, `release.yml`'s `publish` job needs the
matching `environment:` key. Empty on one side and set on the other fails the
upload.

`id-token: write` on that job is what makes the identity available, and the same
identity signs the PEP 740 attestations.

The upload goes through `pypa/gh-action-pypi-publish` rather than `uv publish`,
which the rest of the pipeline is built on, and the attestations are the whole
reason: `uv publish` uploads the ones it finds sitting beside the distributions
and produces none of its own ([astral-sh/uv#15618][uv-attestations]) — `v0.1.0rc1`
went out under it and PyPI reports `No provenance available` for both files.
Whenever uv grows the ability, the step can go back to `uv publish`; until then
the action makes them, and it is what astral themselves reach for.

[uv-attestations]: https://github.com/astral-sh/uv/issues/15618

## The CI matrix

`lint` runs on every change, over the whole repository. Everything else runs
per package, and only for the packages a change affects, which
`.github/scripts/affected.py` works out from the changed files:

- a file under `packages/<name>/` affects that package, one under `meta/`
  affects `meta`;
- anything else outside them — the root `pyproject.toml`, `.github/`,
  `mise.toml`, `LICENSE` — affects every package;
- the root `README.md`, `CONTRIBUTING.md`, `CLAUDE.md` and `intent/` affect
  nothing;
- and a package is affected whenever a package it depends on is, however
  indirectly: a change to utils tests utils, pydantic-field and meta. The graph
  comes from the packages' own `[project] dependencies`, so a new dependency
  between them needs no edit to the script.

A pull request is diffed from its merge base, a push to `main` from the commit
before it. With nothing to diff against — history the clone has never seen —
every file counts as changed. Called from `release.yml`, the diff is replaced by the
package being released and the packages depending on it. The script reads paths on stdin, so what a branch
will run can be seen before pushing it:

```bash
git diff --name-only origin/main...HEAD | python .github/scripts/affected.py
python .github/scripts/affected.py --package utils --dependents
```

For each affected package with tests, cells of python 3.12–3.14 against
django 5.2–6.1: all nine for autodetector and pydantic-field, which wrap the
private methods of django's autodetector, and the diagonal — 3.12 with 5.2,
3.13 with 6.0, 3.14 with 6.1 — for the others, which use only what django
documents. `affected.py` decides which, in `FULL_MATRIX`. Each one installs the package and the siblings it depends on,
editable, with its `test` group and the root `dev` group, and nothing of the
packages it does not depend on — so a module reaching across to one of those
fails there rather than for whoever installed just this one. Then it pins its
django on top and runs the package's tests.

For autodetector, commands and utils, a step before the tests fails the cell
if pydantic is importable at all. A test that needs pydantic skips itself when
it is missing, so a leak would read as a pass, and a package nobody meant to
depend on pydantic would quietly start to.

utils runs twice. Its `JSONEncoder` serializes pydantic models only when
pydantic is installed, and both installs are real ones: utils alone, and utils
under pydantic-field. So the whole suite runs first without pydantic — where
the model test skips, and where an encoder that stopped guarding its pydantic
branch fails on every `Decimal`, `datetime` and `UUID` — and then pydantic is
installed and `tests/serializers` runs again.

`floors`, per package, installs the bottom of its declared ranges instead of
the top, so the floors are versions something has actually run against. Each
package resolves on its own, so its floors are not lifted by a sibling's:
settings' `pydantic>=2.10` is what settings is tested at, not pydantic-field's
`>=2.11.4`. It sits on 3.12: `lowest-direct` resolves django 5.2.0, and django
supports 3.14 only from 5.2.7 on.

`wheel`, per package, builds it and the siblings it depends on as they would be
published, checks them for a namespace `__init__.py` or a path two of them ship,
installs them into a clean environment and runs the package's tests against
them. `meta` has no tests, so it gets only this job, and imports every part.
Between releases the wheels carry development versions, which the `>=0.3.0`
between siblings would turn down, so they are installed with an override that
makes every sibling requirement the wheel built in the same job. The override
ignores the caps as well, which is why `poe lint` checks them on its own, and
why the release runs one more install, from PyPI, before it uploads.

`uv.lock` is not in the repository, and neither is `.python-version`. These are
libraries, so what CI installs should be what somebody installing them today
would get — a lock would have every cell test one frozen resolution and call it
the ranges. The cost is that a bad release upstream turns CI red for reasons no
pull request caused; the version list each job prints is where to look first.

The tools are the exception, and are pinned exactly in the root `dev` group.
They decide what a red build means, so a linter or a type checker moving on its
own turns every branch red at once — which is a bump to make deliberately, in a
commit of its own, rather than to discover. Raising one is `uv add --dev
ruff==<version>`, and whatever it now objects to belongs in the same commit.

## Coverage

Coverage is per package: each has its own `[tool.coverage]` in its
`pyproject.toml`, measuring its own `src`, and `poe cov` writes a
`coverage.xml` into each package's directory.

Each package's `fail_under` is what it measured when it was extracted, rounded
down to an integer — a ratchet, not a target: raise it when the number does,
and set a new package's the same way. For utils it applies to both runs
together; the first, without pydantic, cannot reach the branch that serializes
a model, so it reports with `--cov-fail-under=0` and the second one is held to
the number.

One cell per package — the newest python and django — reports to
[coveralls](https://coveralls.io/github/pinecrew/pined-django) as a parallel
upload, flagged with the package's name, and `coveralls-finished` closes the
build once every cell is done. That is where the badge in the README comes
from. Nothing is carried forward, so a build's number is of the packages it
tested. The upload does not fail the cell it runs in: whether a coverage
service was reachable is not the suite's verdict.
