"""Project format versioning and forward migrations.

Each migration ``N -> N+1`` is a function taking the project.gpkg path.  Opening an
older project first copies it to ``project.gpkg.v<N>.bak``, then runs the chain; on
failure the backup is restored.  Projects from a *newer* format are refused.
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from terragen.core.io import gpkg_store
from terragen.core.io.errors import ProjectFormatError

CURRENT_FORMAT_VERSION = 1

Migration = Callable[[Path], None]
MIGRATIONS: dict[int, Migration] = {}


def _set_version(path: Path, version: int) -> None:
    with closing(sqlite3.connect(path)) as conn, conn:
        gpkg_store.write_meta(conn, {"format_version": str(version)})


def upgrade(path: Path, from_version: int) -> Path:
    """Migrate ``path`` to ``CURRENT_FORMAT_VERSION``; return the backup file path."""
    target = CURRENT_FORMAT_VERSION
    missing = [v for v in range(from_version, target) if v not in MIGRATIONS]
    if missing:
        raise ProjectFormatError(f"no migration available from format version(s) {missing}")
    backup = path.with_name(f"{path.name}.v{from_version}.bak")
    shutil.copy2(path, backup)
    version = from_version
    try:
        for version in range(from_version, target):
            MIGRATIONS[version](path)
            _set_version(path, version + 1)
    except Exception as exc:
        shutil.copy2(backup, path)
        raise ProjectFormatError(
            f"migration {version} -> {version + 1} failed ({exc}); "
            f"original restored, backup kept at {backup}"
        ) from exc
    return backup
