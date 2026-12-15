"""Project I/O exceptions."""

from __future__ import annotations


class ProjectError(Exception):
    """Base class for project-level errors."""


class ProjectFormatError(ProjectError):
    """The project file is corrupt, foreign, or from an unsupported format version."""


class ProjectSaveError(ProjectError):
    """Saving failed; the previous project file is left untouched."""
