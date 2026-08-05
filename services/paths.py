"""Resolves configured data paths so the same .env works in Docker and on a host.

The deployment configures container paths such as /app/steam_data.db. On Windows
or macOS those resolve to a stray location (C:\\app\\...), silently splitting the
application's state across two files. When a configured /app path is used on a
machine that has no /app directory, fall back to the project root instead.
"""

import os

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTAINER_ROOT = "/app"


def _container_root_exists() -> bool:
    """True only for a real POSIX /app directory.

    On Windows a '/app' path silently resolves to C:\\app, and that directory may
    well exist because an earlier run created it — so existence alone is not a
    reliable signal. Only a POSIX host can be the container.
    """
    return os.name == "posix" and os.path.isdir(CONTAINER_ROOT)


def resolve_data_path(configured, default_name) -> str:
    """Returns a usable path for a data file.

    `configured` is the environment-provided value (may be None). `default_name`
    is the file's name relative to the project root.
    """
    if not configured:
        if _container_root_exists():
            return os.path.join(CONTAINER_ROOT, default_name)
        return os.path.join(PROJECT_ROOT, default_name)

    normalised = configured.replace("\\", "/")
    if normalised.startswith(CONTAINER_ROOT + "/") and not _container_root_exists():
        # A container path on a host machine — keep the file name, relocate it.
        return os.path.join(PROJECT_ROOT, os.path.basename(normalised))

    return configured
