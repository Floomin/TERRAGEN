"""In-memory undo/redo for project edits (FR-4), variant A: command objects.

Every edit is a ``Command`` with ``apply`` and ``revert``.  ``History`` owns the undo and
redo stacks and must be the only way edits reach the ``Project`` while a session is open;
mutating the project directly would desynchronise the stacks.

The history is not persisted: it starts empty on ``Project.open`` and is lost on close.
Commands hold immutable snapshots (frozen models), so they could be serialised later
without changing this API.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from terragen.core.constraints.models import Feature
from terragen.core.constraints.params import Parameters
from terragen.core.io.project import Project

DEFAULT_MAX_DEPTH = 200


class Command(ABC):
    label: str

    @abstractmethod
    def apply(self, project: Project) -> None: ...

    @abstractmethod
    def revert(self, project: Project) -> None: ...


@dataclass(frozen=True)
class AddFeature(Command):
    feature: Feature
    label: str = "add"

    def apply(self, project: Project) -> None:
        project.add(self.feature)

    def revert(self, project: Project) -> None:
        project.remove(self.feature.id)


@dataclass(frozen=True)
class RemoveFeature(Command):
    feature: Feature
    label: str = "remove"

    def apply(self, project: Project) -> None:
        project.remove(self.feature.id)

    def revert(self, project: Project) -> None:
        # Re-added at the end of the collection; feature order is not semantic.
        project.add(self.feature)


@dataclass(frozen=True)
class UpdateFeature(Command):
    before: Feature
    after: Feature
    label: str = "edit"

    def apply(self, project: Project) -> None:
        project.update(self.after)

    def revert(self, project: Project) -> None:
        project.update(self.before)


@dataclass(frozen=True)
class SetGlobalParams(Command):
    before: Parameters
    after: Parameters
    label: str = "global parameters"

    def apply(self, project: Project) -> None:
        project.global_params = self.after

    def revert(self, project: Project) -> None:
        project.global_params = self.before


@dataclass(frozen=True)
class Composite(Command):
    """Several commands that undo/redo as one step; ``apply`` is all-or-nothing."""

    commands: tuple[Command, ...]
    label: str = "transaction"

    def apply(self, project: Project) -> None:
        done: list[Command] = []
        try:
            for command in self.commands:
                command.apply(project)
                done.append(command)
        except Exception:
            for command in reversed(done):
                command.revert(project)
            raise

    def revert(self, project: Project) -> None:
        for command in reversed(self.commands):
            command.revert(project)


class History:
    def __init__(self, project: Project, max_depth: int = DEFAULT_MAX_DEPTH) -> None:
        if max_depth < 1:
            raise ValueError("max_depth must be >= 1")
        self.project = project
        self.max_depth = max_depth
        self._undo: list[Command] = []
        self._redo: list[Command] = []
        self._pending: list[Command] | None = None  # open transaction buffer

    # --- state -----------------------------------------------------------------

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    @property
    def undo_label(self) -> str | None:
        return self._undo[-1].label if self._undo else None

    @property
    def redo_label(self) -> str | None:
        return self._redo[-1].label if self._redo else None

    def clear(self) -> None:
        if self._pending is not None:
            raise RuntimeError("cannot clear history inside a transaction")
        self._undo.clear()
        self._redo.clear()

    # --- executing ---------------------------------------------------------------

    def execute(self, command: Command) -> None:
        """Apply ``command``; record it only if it succeeded."""
        command.apply(self.project)
        if self._pending is not None:
            self._pending.append(command)
            return
        self._record(command)

    @contextmanager
    def transaction(self, label: str = "transaction") -> Iterator[None]:
        """Group edits into one undo step; any exception rolls everything back.

        Nested transactions are flattened into the outermost one.
        """
        if self._pending is not None:
            yield
            return
        self._pending = []
        try:
            yield
        except BaseException:
            pending, self._pending = self._pending, None
            for command in reversed(pending):
                command.revert(self.project)
            raise
        pending, self._pending = self._pending, None
        if pending:
            self._record(pending[0] if len(pending) == 1 else Composite(tuple(pending), label))

    def undo(self) -> bool:
        self._require_no_transaction()
        if not self._undo:
            return False
        command = self._undo.pop()
        command.revert(self.project)
        self._redo.append(command)
        return True

    def redo(self) -> bool:
        self._require_no_transaction()
        if not self._redo:
            return False
        command = self._redo.pop()
        command.apply(self.project)
        self._undo.append(command)
        return True

    # --- convenience wrappers ----------------------------------------------------

    def add(self, feature: Feature) -> None:
        self.execute(AddFeature(feature))

    def update(self, feature: Feature) -> None:
        self.execute(UpdateFeature(self.project.get(feature.id), feature))

    def remove(self, feature_id: str) -> None:
        self.execute(RemoveFeature(self.project.get(feature_id)))

    def set_global_params(self, params: Parameters) -> None:
        self.execute(SetGlobalParams(self.project.global_params, params))

    # --- internals -----------------------------------------------------------------

    def _record(self, command: Command) -> None:
        self._undo.append(command)
        self._redo.clear()
        del self._undo[: -self.max_depth]

    def _require_no_transaction(self) -> None:
        if self._pending is not None:
            raise RuntimeError("undo/redo is not allowed inside a transaction")
