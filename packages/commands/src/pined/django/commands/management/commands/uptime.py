import os
from pathlib import Path
from typing import override

from django.core.management.base import BaseCommand, CommandError, CommandParser

from pined.django.commands import uptime


class Command(BaseCommand):
    """
    Report how long the application has been up.

    Process uptime answers the wrong question: gunicorn and uvicorn
    recycle workers, so a worker is routinely younger than the app. The
    start-up sequence stamps the file with `-s`, later calls measure
    against its mtime.
    """

    help = "Report uptime"

    @override
    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("-s", "--start", action="store_true", help="Restamp the file, resetting uptime")
        parser.add_argument("--filename", action="store_true", help="Print the path of the stamp file and exit")
        parser.add_argument("--path", type=Path, help="Path to stamp file to use instead of the default location")

    def get_uptime(self, start: bool = False, verbosity: int = 1, path: Path | None = None) -> str:
        file = uptime.get_file_name(path)
        directory = file.parent
        directory.mkdir(parents=True, exist_ok=True)

        # The default is ours to make and ours to vouch for; a directory a
        # deployment named outright is its own business, and policing that
        # one would refuse `/tmp` — the obvious thing to reach for, and the
        # place the default just left.
        if directory == uptime.get_runtime_dir():
            # `lstat`, so a symlink planted where the directory should be is
            # judged by whoever planted it rather than by what it points at.
            # Somebody else's is somebody else's: whoever got there first can
            # leave a stamp with a forged mtime, or a symlink for `touch` to
            # follow and create the target of.
            if hasattr(os, "getuid") and os.lstat(directory).st_uid != os.getuid():
                msg = f"{directory} belongs to another user"
                raise CommandError(msg)

            # Not `mkdir(mode=...)`, which applies only to a directory it
            # created itself — and only to the last one. Said outright, so a
            # directory left over from a looser umask is narrowed too.
            directory.chmod(0o700)

        if not file.exists() or start:
            file.touch()
            if verbosity > 1:
                self.stdout.write(f"{'Recreated' if start else 'Created'} {file}\n")
        elif verbosity > 1:
            self.stdout.write(f"Checked {file}\n")

        return str(uptime.get_uptime(file))

    @override
    def handle(self, *args, **options) -> None:
        path = options.get("path")

        filename_only = options.get("filename", False)
        if filename_only:
            self.stdout.write(f"{uptime.get_file_name(path)}\n")
            return

        start = options.get("start", False)
        verbosity = options.get("verbosity", 1)
        self.stdout.write(f"{self.get_uptime(start, verbosity, path)}\n")
