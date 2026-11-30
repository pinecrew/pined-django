import os
import sys
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

DIRECTORY = "pined-django"
"""
What the stamp file's directory is called wherever it ends up.
"""


def get_runtime_dir() -> Path:
    """
    Directory to keep the stamp file in, one per user of the machine.

    The requirement is a directory every process of the application
    resolves identically and nobody else can write to — the start-up
    sequence stamps the file and the workers read it back, and a
    world-writable location lets a local user forge the answer or plant
    a symlink for `touch` to follow.

    `tempfile.gettempdir()` is not it: on macOS `$TMPDIR` belongs to a
    bootstrap namespace, so a launchd daemon and a shell get different
    ones. Neither is a bare `/tmp`, which `systemd-tmpfiles` empties on
    a timer — ten days, by default — resetting the uptime of exactly
    the long-lived application the command exists for.

    Returns:
        `$RUNTIME_DIRECTORY` where systemd declared one, otherwise the
        per-user runtime or application directory of the platform, and
        `/tmp` as the last resort. Containers land on that last one,
        where nothing sweeps it and nobody else is logged in.
    """

    if runtime := os.environ.get("RUNTIME_DIRECTORY"):
        # systemd's `RuntimeDirectory=`, colon-separated where there are several.
        return Path(runtime.partition(":")[0]) / DIRECTORY

    match sys.platform:
        case "win32":
            return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / DIRECTORY
        case "darwin":
            # `Caches` is the other candidate, and the system is entitled
            # to empty it — which is the problem being solved here.
            return Path.home() / "Library" / "Application Support" / DIRECTORY
        case _:
            if xdg := os.environ.get("XDG_RUNTIME_DIR"):
                return Path(xdg) / DIRECTORY
            # `getuid` so that two users on one host do not meet in `/tmp`.
            return Path("/tmp") / f"{DIRECTORY}-{os.getuid()}"


def get_file_name(path: Path | None = None) -> Path:
    """
    Path of the stamp file for the current project.

    The project name comes from `DJANGO_SETTINGS_MODULE`, which every
    entry point resolves the same way. `PINED["UPTIME_STAMP_PATH"]`
    overrides the location outright, for a deployment whose start-up
    sequence and workers do not run as the same user — no per-user
    directory can serve both.

    Args:
        path: Path to the target file. Must include filename.

    Raises:
        ImproperlyConfigured: `PINED` is set to something other than a dict.
    """

    if path:
        return path

    # The same rule, and message, as the autodetector's reading of `PINED`:
    # anything but a dict is a configuration error, not an `AttributeError`.
    options = getattr(settings, "PINED", {})
    if not isinstance(options, dict):
        msg = "PINED must be a dict."
        raise ImproperlyConfigured(msg)

    if configured := options.get("UPTIME_STAMP_PATH"):
        return Path(configured)

    # `settings.configure()` leaves the module unset; such a setup should pass `path`.
    project = (settings.SETTINGS_MODULE or "django").partition(".")[0]
    return get_runtime_dir() / f"uptime.{project}"


def get_uptime(path: Path | None = None) -> timedelta | None:
    """
    How long ago the stamp file was stamped.

    Read-only, for a healthcheck view or anything else that wants the
    number rather than the command's output: nothing is created, and no
    directory is checked or narrowed. `uptime -s` does that part.

    Args:
        path: Path to the stamp file. Must include filename.

    Returns:
        Time since the stamp, or `None` when nothing stamped the file.
    """

    try:
        mtime = get_file_name(path).stat().st_mtime
    except FileNotFoundError:
        return None
    # Epoch seconds, not local wall clock: subtracting naive datetimes
    # gains or drops an hour across a DST shift.
    return timedelta(seconds=time.time() - mtime)
