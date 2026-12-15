from __future__ import annotations

import pytest
from pydantic import ValidationError
from shapely.geometry import Point

from terragen.core.constraints.models import Flag, Peak
from terragen.core.constraints.params import Parameters
from terragen.core.history import History
from terragen.core.io.project import Project


def peak(pid: str, x: float = 0.0) -> Peak:
    return Peak(id=pid, geometry=Point(x, 0))


@pytest.fixture
def history(project: Project) -> History:
    return History(project)


def ids(project: Project) -> set[str]:
    return {f.id for f in project.features}


def test_add_undo_redo(history: History) -> None:
    history.add(peak("a"))
    assert ids(history.project) == {"a"} and history.can_undo and not history.can_redo
    assert history.undo()
    assert ids(history.project) == set() and history.can_redo
    assert history.redo()
    assert ids(history.project) == {"a"}


def test_update_and_remove_roundtrip(history: History) -> None:
    original = peak("a", 1.0)
    history.add(original)
    moved = original.with_changes(geometry=Point(9, 9), name="moved")
    history.update(moved)
    history.remove("a")
    assert ids(history.project) == set()

    history.undo()  # remove
    assert history.project.get("a") == moved
    history.undo()  # update
    assert history.project.get("a") == original
    history.redo()
    assert history.project.get("a") == moved


def test_global_params_undo(history: History) -> None:
    before = history.project.global_params
    history.set_global_params(Parameters(amplitude_m=42.0))
    assert history.project.global_params.amplitude_m == 42.0
    assert history.undo_label == "global parameters"
    history.undo()
    assert history.project.global_params == before


def test_new_edit_clears_redo(history: History) -> None:
    history.add(peak("a"))
    history.undo()
    assert history.can_redo
    history.add(peak("b"))
    assert not history.can_redo and not history.redo()


def test_undo_redo_on_empty_return_false(history: History) -> None:
    assert not history.undo() and not history.redo()
    assert history.undo_label is None and history.redo_label is None


def test_failed_command_is_not_recorded(history: History) -> None:
    history.add(peak("a"))
    with pytest.raises(ValueError, match="duplicate"):
        history.add(peak("a"))
    with pytest.raises(KeyError):
        history.remove("missing")
    history.undo()
    assert not history.can_undo  # only the single successful add was recorded


def test_invalid_edit_never_reaches_history(history: History) -> None:
    history.add(peak("a"))
    with pytest.raises(ValidationError):
        history.update(history.project.get("a").with_changes(flag=Flag.HARD))  # hard, no height
    assert history.undo_label == "add"


def test_transaction_is_one_step(history: History) -> None:
    with history.transaction("draw delta"):
        history.add(peak("a"))
        history.add(peak("b"))
        history.set_global_params(Parameters(roughness=0.9))
    assert history.undo_label == "draw delta"
    history.undo()
    assert ids(history.project) == set()
    assert history.project.global_params == Parameters()
    history.redo()
    assert ids(history.project) == {"a", "b"} and history.project.global_params.roughness == 0.9


def test_transaction_rolls_back_on_error(history: History) -> None:
    history.add(peak("keep"))
    with pytest.raises(RuntimeError), history.transaction():
        history.add(peak("a"))
        history.remove("keep")
        raise RuntimeError("boom")
    assert ids(history.project) == {"keep"}
    history.undo()  # only the first add is on the stack
    assert ids(history.project) == set() and not history.can_undo


def test_nested_transactions_flatten_and_single_command_unwrapped(history: History) -> None:
    with history.transaction("outer"):
        history.add(peak("a"))
        with history.transaction("inner"):
            history.add(peak("b"))
    assert history.undo_label == "outer"
    history.undo()
    assert ids(history.project) == set()

    with history.transaction("single"):
        history.add(peak("c"))
    assert history.undo_label == "add"  # one command is not wrapped
    with history.transaction("empty"):
        pass
    assert history.undo_label == "add"


def test_undo_forbidden_inside_transaction(history: History) -> None:
    history.add(peak("a"))
    with pytest.raises(RuntimeError, match="not allowed"), history.transaction():
        history.undo()
    assert ids(history.project) == {"a"}  # the failed transaction left no trace


def test_max_depth_drops_oldest(project: Project) -> None:
    history = History(project, max_depth=2)
    for pid in "abc":
        history.add(peak(pid))
    assert history.undo() and history.undo() and not history.undo()
    assert ids(project) == {"a"}  # "a" fell off the stack and is no longer undoable
    with pytest.raises(ValueError, match="max_depth"):
        History(project, max_depth=0)


def test_history_does_not_survive_reopen(history: History) -> None:
    history.add(peak("a"))
    history.project.save()
    fresh = History(Project.open(history.project.root))
    assert ids(fresh.project) == {"a"} and not fresh.can_undo
