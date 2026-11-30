"""
Prints the CI matrix of the workspace members a change affects.

A member is affected by a file of its own directory, and by any member it
depends on, however indirectly: `pined-django-pydantic-field` runs on a
change to `pined-django-utils`, and `pined-django` runs on a change to any of
them. A file outside every member — the root `pyproject.toml`, `.github/`,
`mise.toml` — affects them all, except the documents that ship nowhere. The
graph is read from the members' own `[project] dependencies`, so a new
dependency between them needs no edit here.

The output is a JSON object of three lists: `packages`, the members with
tests, for the jobs that run them once each; `cells`, the python and django
pairs each of those runs its tests on; `wheels`, every affected member, for
the job that builds them. Any list may be empty, and then its jobs are
skipped.

Most members run on the diagonal of the versions: each python once and each
django once, which is enough for code that touches neither's internals — a
break that needs one particular python with one particular django is not
something it can have. The members in `FULL_MATRIX` wrap the private methods
of django's autodetector, where nothing is promised from one release to the
next, and they run on every pair.

`--package` names one member instead of a diff, for `workflow_call`; with
`--dependents`, the members depending on it come along, as they would for a
change to it.

`--tag` is the release's mode: it names the member a tag releases, its
version, and what the release job installs it with, as `key=value` lines for
`$GITHUB_OUTPUT`. A tag whose prefix is no member's fails, rather than
releasing nothing or the wrong thing.

`--check-pins` holds every requirement of one member on another to the
policy: `>=X.Y.Z,<B`, where `B` is the next breaking version, `0.(Y+1)` before
1.0 and `X+1` after it. CI installs the siblings from the tree with an
override, so nothing else would notice a requirement without an upper bound,
or one whose bound is off by a release.

Examples:
    ```bash
    git diff --name-only origin/main...HEAD | python .github/scripts/affected.py
    ```

    ```bash
    python .github/scripts/affected.py --package utils --dependents
    ```

    ```bash
    python .github/scripts/affected.py --tag pydantic-field-0.3.0
    ```

    ```bash
    python .github/scripts/affected.py --check-pins
    ```
"""

import argparse
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Prose about the repository, not about anything a member builds or tests.
UNAFFECTING = frozenset({"README.md", "CONTRIBUTING.md", "CLAUDE.md"})
UNAFFECTING_DIRECTORIES = ("intent/",)
# Oldest to newest, so `zip` pairs them into the diagonal.
PYTHONS = ("3.12", "3.13", "3.14")
DJANGOS = ("5.2", "6.0", "6.1")
# Members whose code wraps `MigrationAutodetector`'s private methods.
FULL_MATRIX = frozenset({"autodetector", "pydantic-field"})
REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
# What follows a tag's prefix: a version, which starts with a digit; tags carry no `v`.
VERSION = re.compile(r"[0-9][A-Za-z0-9.+!-]*")
# A pre-release or development segment, as PEP 440 spells them: `0.3.1rc1`, `1.0b2`, `0.4.0.dev3`.
PRERELEASE = re.compile(r"(a|b|c|rc|alpha|beta|pre|preview|dev)[0-9]*", re.IGNORECASE)
# The one shape a requirement between members may take, whitespace aside.
PIN = re.compile(r">=(?P<major>[0-9]+)\.(?P<minor>[0-9]+)\.[0-9]+,<(?P<upper>[0-9]+(?:\.[0-9]+)?)")


def canonical(name: str) -> str:
    """
    Normalizes a distribution name the way PEP 503 compares them.

    Args:
        name: A distribution name as written.

    Returns:
        The name lowercased, with every run of `-`, `_` and `.` made one `-`.
    """

    return re.sub(r"[-_.]+", "-", name).lower()


@dataclass(frozen=True)
class Member:
    """
    A distribution of the workspace, as its `pyproject.toml` declares it.

    Attributes:
        name: The directory name, which is also the member's tag prefix.
        directory: The directory, relative to the repository root.
        distribution: The `[project] name`, normalized.
        requires: The names of its `[project] dependencies`, normalized.
        requirements: Its `[project] dependencies` as written, keyed by the
            normalized name.
        groups: `PATH:GROUP` of the root `dev` group and of its own `test`
            group, when it has one.
        tests: Whether it has tests to run, which `meta` does not.
    """

    name: str
    directory: str
    distribution: str
    requires: frozenset[str]
    requirements: dict[str, str]
    groups: tuple[str, ...]
    tests: bool


def members(root: Path = ROOT) -> dict[str, Member]:
    """
    Reads the workspace members named in the root `pyproject.toml`.

    Args:
        root: The repository root.

    Returns:
        Every member by its directory name, which is also its tag prefix.
    """

    workspace = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["uv"]["workspace"]
    found = {}
    for pattern in workspace["members"]:
        for path in sorted(root.glob(pattern)):
            if not (path / "pyproject.toml").is_file():
                continue
            config = tomllib.loads((path / "pyproject.toml").read_text())
            requirements = {
                canonical(match.group()): requirement
                for requirement in config["project"].get("dependencies", [])
                if (match := REQUIREMENT_NAME.match(requirement))
            }
            directory = path.relative_to(root).as_posix()
            groups = ["pyproject.toml:dev"]
            if "test" in config.get("dependency-groups", {}):
                groups.append(f"{directory}/pyproject.toml:test")
            found[path.name] = Member(
                name=path.name,
                directory=directory,
                distribution=canonical(config["project"]["name"]),
                requires=frozenset(requirements),
                requirements=requirements,
                groups=tuple(groups),
                tests=(path / "tests").is_dir(),
            )
    return found


def dependencies(member: Member, workspace: dict[str, Member]) -> set[str]:
    """
    Collects a member and every member it depends on, transitively.

    Args:
        member: The member to start from.
        workspace: Every member, as `members` returns them.

    Returns:
        The names of the members, the starting one included.
    """

    by_distribution = {each.distribution: each for each in workspace.values()}
    found = {member.name}
    pending = [member]
    while pending:
        for distribution in pending.pop().requires:
            if (required := by_distribution.get(distribution)) and required.name not in found:
                found.add(required.name)
                pending.append(required)
    return found


def dependents(names: set[str], workspace: dict[str, Member]) -> set[str]:
    """
    Adds to a set of members every member that depends on one of them.

    Args:
        names: The members affected directly.
        workspace: Every member, as `members` returns them.

    Returns:
        The members given and all their reverse dependencies, transitively.
    """

    return {name for name, member in workspace.items() if dependencies(member, workspace) & names}


def affected(paths: list[str], workspace: dict[str, Member]) -> set[str]:
    """
    Decides which members a set of changed files affects.

    Args:
        paths: Changed files, relative to the repository root.
        workspace: Every member, as `members` returns them.

    Returns:
        The names of the affected members, reverse dependencies included.
    """

    directly = set()
    for path in paths:
        if path in UNAFFECTING or path.startswith(UNAFFECTING_DIRECTORIES):
            continue
        owner = next((member for member in workspace.values() if path.startswith(f"{member.directory}/")), None)
        if owner is None:
            return set(workspace)
        directly.add(owner.name)
    return dependents(directly, workspace)


def cells(name: str) -> list[tuple[str, str]]:
    """
    The python and django pairs a member's tests run on.

    Args:
        name: The member's directory name.

    Returns:
        Every pair for a member in `FULL_MATRIX`, the diagonal for the rest.
        Either way the newest pair is among them, and it is the one that
        reports coverage.
    """

    if name in FULL_MATRIX:
        return [(python, django) for python in PYTHONS for django in DJANGOS]
    return list(zip(PYTHONS, DJANGOS, strict=True))


def matrix(names: set[str], workspace: dict[str, Member]) -> dict[str, list[dict[str, object]]]:
    """
    Describes the affected members for the jobs of `ci.yml`.

    Args:
        names: The affected members.
        workspace: Every member, as `members` returns them.

    Returns:
        `packages`, the members with tests, and `wheels`, all of them. Each
        entry carries what a job needs to install, test or build the member:
        `closure` is the distributions to build with it, `groups` the
        `--group` arguments of its test environment, and `pydantic` whether
        that environment is meant to have pydantic in it. `cells` pairs each
        member with tests with a python and a django to run on, and marks
        the newest pair as the one to report coverage from.
    """

    entries = []
    for name in sorted(names):
        member = workspace[name]
        closure = [workspace[each] for each in sorted(dependencies(member, workspace))]
        entries.append(
            {
                "name": member.name,
                "directory": member.directory,
                "distribution": member.distribution,
                "closure": sorted(each.distribution for each in closure),
                "groups": list(member.groups),
                "pydantic": any("pydantic" in each.requires for each in closure),
                "tests": member.tests,
            }
        )
    tested = [entry for entry in entries if entry["tests"]]
    newest = (PYTHONS[-1], DJANGOS[-1])
    pairs = [
        {"package": entry, "python": python, "django": django, "coverage": (python, django) == newest}
        for entry in tested
        for python, django in cells(str(entry["name"]))
    ]
    return {"packages": tested, "cells": pairs, "wheels": entries}


def released(tag: str, workspace: dict[str, Member]) -> tuple[Member, str]:
    """
    Finds the member a release tag is for.

    The prefix is matched against the members rather than split at a `-`:
    `pydantic-field-0.3.0` has two.

    Args:
        tag: The tag, `<directory name>-<version>`.
        workspace: Every member, as `members` returns them.

    Returns:
        The member, and the version the tag gives it.

    Raises:
        ValueError: When no member's directory name prefixes the tag, or what
            follows it is not a version.
    """

    for name in sorted(workspace, key=len, reverse=True):
        version = tag.removeprefix(f"{name}-")
        if version != tag and VERSION.fullmatch(version):
            return workspace[name], version
    message = f"tag {tag!r} is not `<member>-<version>` for any of: {', '.join(sorted(workspace))}"
    raise ValueError(message)


def siblings(member: Member, workspace: dict[str, Member]) -> list[str]:
    """
    The requirements of a member on other members, as written, less spaces.

    Args:
        member: The member whose requirements to take.
        workspace: Every member, as `members` returns them.

    Returns:
        One requirement per sibling, sorted, each with no whitespace in it,
        so a shell can split the list on spaces.
    """

    distributions = {each.distribution for each in workspace.values()}
    return sorted(
        "".join(requirement.split()) for name, requirement in member.requirements.items() if name in distributions
    )


def breaking(major: int, minor: int) -> str:
    """
    The first version that may break what `major.minor` promises.

    Args:
        major: The major version of the floor.
        minor: Its minor version.

    Returns:
        `0.(minor+1)` before 1.0, `(major+1)` from it on.
    """

    return f"0.{minor + 1}" if major == 0 else str(major + 1)


def pin_errors(workspace: dict[str, Member]) -> list[str]:
    """
    Checks every requirement of one member on another against the policy.

    Args:
        workspace: Every member, as `members` returns them.

    Returns:
        One message per requirement that is not `>=X.Y.Z,<B` with `B` the
        next breaking version; empty when all of them are.
    """

    errors = []
    for member in workspace.values():
        for requirement in siblings(member, workspace):
            name = REQUIREMENT_NAME.match(requirement)
            assert name is not None  # `siblings` only returns what matched
            specifier = requirement[name.end() :]
            match = PIN.fullmatch(specifier)
            if match is None:
                errors.append(f"{member.directory}: {requirement!r} is not `>=X.Y.Z,<B`")
                continue
            expected = breaking(int(match["major"]), int(match["minor"]))
            if match["upper"] != expected:
                errors.append(f"{member.directory}: {requirement!r} should stop at `<{expected}`")
    return errors


def main() -> None:
    """
    Prints the matrix of the changed paths or the `--package` override, the
    member a `--tag` releases, or what `--check-pins` finds wrong.
    """

    parser = argparse.ArgumentParser(description="The CI matrix of the members a change affects.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--package", help="exactly this member, whatever changed; for `workflow_call`")
    mode.add_argument("--tag", help="the member and version this tag releases; for `release.yml`")
    mode.add_argument("--check-pins", action="store_true", help="requirements between members follow the policy")
    parser.add_argument("--dependents", action="store_true", help="with `--package`, add the members depending on it")
    arguments = parser.parse_args()
    if arguments.dependents and arguments.package is None:
        parser.error("--dependents goes with --package")
    workspace = members()
    if arguments.check_pins:
        if errors := pin_errors(workspace):
            sys.exit("\n".join(errors))
        return
    if arguments.tag is not None:
        try:
            member, version = released(arguments.tag, workspace)
        except ValueError as error:
            sys.exit(str(error))
        lines = [
            f"name={member.name}",
            f"directory={member.directory}",
            f"distribution={member.distribution}",
            f"version={version}",
            f"siblings={' '.join(siblings(member, workspace))}",
            f"prerelease={'true' if PRERELEASE.search(version) else 'false'}",
            f"groups={' '.join(member.groups)}",
            f"tests={'true' if member.tests else 'false'}",
        ]
        sys.stdout.write("\n".join(lines) + "\n")
        return
    if arguments.package is None:
        names = affected([line.strip() for line in sys.stdin if line.strip()], workspace)
    elif arguments.package in workspace:
        names = {arguments.package}
        if arguments.dependents:
            names = dependents(names, workspace)
    else:
        sys.exit(f"no workspace member {arguments.package!r}; there are: {', '.join(sorted(workspace))}")
    sys.stdout.write(json.dumps(matrix(names, workspace)) + "\n")


if __name__ == "__main__":
    main()
