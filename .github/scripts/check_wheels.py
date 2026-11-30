"""
Fails when the wheels in a directory would break the `pined` namespace.

`pined`, `pined.django` and `pined.django.db` are shared by every
distribution of the workspace. An `__init__.py` in any of them turns the
namespace into a regular package, and whichever wheel brought it shadows the
modules of all the others. Two wheels shipping the same file are the quieter
version of the same thing: whichever installs last wins, and uninstalling
either takes the file from both.

Example:
    ```bash
    python .github/scripts/check_wheels.py dist/
    ```
"""

import sys
import zipfile
from collections import defaultdict
from pathlib import Path

NAMESPACES = ("pined", "pined/django", "pined/django/db")
FORBIDDEN = frozenset(f"{namespace}/__init__.py" for namespace in NAMESPACES)


def problems(wheels: list[Path]) -> list[str]:
    """
    Lists what is wrong with a set of wheels meant to be installed together.

    Args:
        wheels: The wheels, each a path to a `.whl` file.

    Returns:
        One line per problem, empty when there is none.
    """

    found = []
    owners: defaultdict[str, list[str]] = defaultdict(list)
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            names = [name for name in archive.namelist() if not name.endswith("/")]
        found.extend(f"{wheel.name}: ships {name}" for name in sorted(FORBIDDEN.intersection(names)))
        for name in names:
            owners[name].append(wheel.name)
    found.extend(
        f"{name}: shipped by {', '.join(sorted(owned))}" for name, owned in sorted(owners.items()) if len(owned) > 1
    )
    return found


def main(directory: str) -> None:
    """
    Checks every wheel in a directory and exits with the verdict.

    Args:
        directory: Where `uv build` put the wheels.
    """

    wheels = sorted(Path(directory).glob("*.whl"))
    # An empty directory has nothing wrong with it, and nothing checked either.
    if not wheels:
        sys.exit(f"no wheels in {directory}")
    if found := problems(wheels):
        sys.exit("\n".join(found))
    sys.stdout.write(f"{len(wheels)} wheels, no namespace leaks\n")


if __name__ == "__main__":
    match sys.argv:
        case [_, directory]:
            main(directory)
        case _:
            sys.exit(f"usage: {sys.argv[0]} <directory of wheels>")
