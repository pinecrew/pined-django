"""
Catalogs on disk for the translation tests.

The `.po` files next to this module are the texts the tests start from, read
byte for byte.
"""

import pathlib

HERE = pathlib.Path(__file__).parent


def load(name: str) -> str:
    """
    The text of a catalog kept next to this module, line endings as written.

    Args:
        name: Its file name, without `.po`.

    Returns:
        Its text.
    """

    return (HERE / f"{name}.po").read_bytes().decode()


def write(path: str | pathlib.Path, text: str) -> pathlib.Path:
    """
    Put a file on disk, directories and all, line endings as `text` has them.

    Args:
        path: Where it goes.
        text: Its contents.

    Returns:
        The file.
    """

    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")
    return path
