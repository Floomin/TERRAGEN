from __future__ import annotations

import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

import pyogrio
import pytest
from shapely.geometry import Point

from conftest import populate
from terragen.core.constraints.models import Peak, Zone
from terragen.core.constraints.params import Parameters
from terragen.core.io import gpkg_store, migrations
from terragen.core.io.errors import ProjectError, ProjectFormatError, ProjectSaveError
from terragen.core.io.project import Project


def by_id(project: Project) -> dict[str, object]:
    return {f.id: f for f in project.features}


def test_create_layout(project: Project) -> None:
    for sub in ("rasters", "cache", "exports"):
        assert (project.root / sub).is_dir()
    layers = {str(n): g for n, g in pyogrio.list_layers(project.gpkg_path)}
    assert set(layers) == {"peaks", "rivers", "lakes", "zones", "terragen_meta"}
    assert layers["terragen_meta"] is None  # registered as a non-spatial attributes table


def test_meta_table_registered_in_gpkg_contents(project: Project) -> None:
    with closing(sqlite3.connect(project.gpkg_path)) as conn:
        (data_type,) = conn.execute(
            "SELECT data_type FROM gpkg_contents WHERE table_name = 'terragen_meta'"
        ).fetchone()
    assert data_type == "attributes"


def test_roundtrip_all_kinds(project: Project) -> None:
    populate(project)
    project.global_params = Parameters(amplitude_m=777.0)
    project.save()

    reopened = Project.open(project.root)
    assert reopened.meta == project.meta
    assert reopened.global_params == project.global_params
    assert by_id(reopened) == by_id(project)  # exact, incl. geometry, JSON columns, NULLs
    p1 = reopened.get("p1")
    assert isinstance(p1, Peak) and p1.pinned and p1.attrs["tags"] == ["a", "b"]
    assert p1.params == {"ruggedness": 0.9}


def test_roundtrip_empty_project(project: Project) -> None:
    project.save()
    reopened = Project.open(project.root)
    assert reopened.features == []
    assert reopened.meta.seed == 42


def test_save_replaces_layers_and_handles_removal(project: Project) -> None:
    populate(project)
    project.save()
    project.remove("p1")
    project.update(project.get("p2").with_changes(name="renamed"))
    project.save()
    reopened = Project.open(project.root)
    assert "p1" not in by_id(reopened)
    assert reopened.get("p2").name == "renamed"
    assert len(reopened.features) == 5


def test_geographic_project_requires_working_crs(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="working_crs is required"):
        Project.create(tmp_path / "a", name="x", seed=1, crs="EPSG:4326")
    with pytest.raises(ValueError, match="metre"):
        Project.create(tmp_path / "b", name="x", seed=1, crs="EPSG:4326", working_crs="EPSG:4326")
    p = Project.create(
        tmp_path / "c", name="x", seed=2**63 + 5, crs="EPSG:4326", working_crs="EPSG:32636"
    )
    p.add(Peak(geometry=Point(30.123456789, 50.987654321)))
    p.save()
    q = Project.open(tmp_path / "c")
    assert (q.meta.crs, q.meta.working_crs, q.meta.seed) == ("EPSG:4326", "EPSG:32636", 2**63 + 5)
    assert q.of_type(Peak)[0].geometry.equals_exact(Point(30.123456789, 50.987654321), 0)


def test_create_twice_fails(project: Project) -> None:
    with pytest.raises(ProjectError, match="already exists"):
        Project.create(project.root, name="again", seed=1, crs="EPSG:32636")


def test_add_update_remove_guards(project: Project) -> None:
    peak = Peak(id="a", geometry=Point(0, 0))
    project.add(peak)
    with pytest.raises(ValueError, match="duplicate"):
        project.add(peak)
    with pytest.raises(KeyError):
        project.get("missing")
    with pytest.raises(ValueError, match="kind"):
        project.update(Zone(id="a", geometry=Point(0, 0).buffer(1)))


def test_effective_parameters_via_project(project: Project) -> None:
    populate(project)
    eff = project.effective_parameters(project.get("p1"))
    assert eff.ruggedness == 0.9  # object override
    assert eff.amplitude_m == 2500.0  # from zone z1 (p1 at (5, 5) is inside)
    assert project.effective_parameters(project.get("p2")).amplitude_m == 1000.0


def test_corrupt_row_reports_layer_and_id(project: Project) -> None:
    populate(project)
    project.save()
    # Plain sqlite3 cannot UPDATE a spatial layer (rtree triggers need GDAL's ST_* functions),
    # so corrupt the row through GDAL.
    frame = pyogrio.read_dataframe(project.gpkg_path, layer="peaks")
    frame.loc[frame["id"] == "p1", "elevation_m"] = float("nan")  # hard peak without height
    pyogrio.write_dataframe(frame, project.gpkg_path, layer="peaks", driver="GPKG")
    with pytest.raises(ProjectFormatError, match=r"peaks.*p1"):
        Project.open(project.root)


def test_open_foreign_or_missing(tmp_path: Path) -> None:
    with pytest.raises(ProjectError, match="not found"):
        Project.open(tmp_path)
    (tmp_path / "project.gpkg").write_bytes(b"not a database at all")
    with pytest.raises(ProjectFormatError):
        Project.open(tmp_path)


def test_failed_save_keeps_previous_file(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    populate(project)
    project.save()
    before = project.gpkg_path.read_bytes()

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("disk full")

    project.remove("p2")
    monkeypatch.setattr(gpkg_store, "write_layers", boom)
    with pytest.raises(ProjectSaveError, match="disk full"):
        project.save()
    assert project.gpkg_path.read_bytes() == before
    assert not list(project.root.glob("*.saving*"))
    monkeypatch.undo()
    assert len(Project.open(project.root).features) == 6


# --- format migrations -------------------------------------------------------------


def _downgrade_to_v1(project: Project) -> None:
    with closing(sqlite3.connect(project.gpkg_path)) as conn, conn:
        gpkg_store.write_meta(conn, {"format_version": "1"})


def test_migration_runs_with_backup(project: Project, monkeypatch: pytest.MonkeyPatch) -> None:
    populate(project)
    project.save()
    seen: list[Path] = []

    def v1_to_v2(path: Path) -> None:
        seen.append(path)
        with closing(sqlite3.connect(path)) as conn, conn:
            gpkg_store.write_meta(conn, {"migrated_marker": "yes"})

    monkeypatch.setattr(migrations, "CURRENT_FORMAT_VERSION", 2)
    monkeypatch.setitem(migrations.MIGRATIONS, 1, v1_to_v2)
    _downgrade_to_v1(project)

    reopened = Project.open(project.root)
    assert seen == [project.gpkg_path]
    assert gpkg_store.read_meta(project.gpkg_path)["format_version"] == "2"
    assert gpkg_store.read_meta(project.gpkg_path)["migrated_marker"] == "yes"
    assert (project.root / "project.gpkg.v1.bak").is_file()
    assert by_id(reopened) == by_id(project)


def test_failed_migration_restores_original(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    populate(project)
    project.save()

    def broken(path: Path) -> None:
        with closing(sqlite3.connect(path)) as conn, conn:
            gpkg_store.write_meta(conn, {"half_done": "1"})
        raise RuntimeError("bad migration")

    monkeypatch.setattr(migrations, "CURRENT_FORMAT_VERSION", 2)
    monkeypatch.setitem(migrations.MIGRATIONS, 1, broken)
    _downgrade_to_v1(project)
    with pytest.raises(ProjectFormatError, match="bad migration"):
        Project.open(project.root)
    meta = gpkg_store.read_meta(project.gpkg_path)
    assert meta["format_version"] == "1" and "half_done" not in meta


def test_missing_migration_and_newer_format_refused(
    project: Project, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(migrations, "CURRENT_FORMAT_VERSION", 2)  # no migration registered
    _downgrade_to_v1(project)
    with pytest.raises(ProjectFormatError, match="no migration"):
        Project.open(project.root)
    assert not list(project.root.glob("*.bak"))

    monkeypatch.undo()
    with closing(sqlite3.connect(project.gpkg_path)) as conn, conn:
        gpkg_store.write_meta(conn, {"format_version": "99"})
    with pytest.raises(ProjectFormatError, match="newer"):
        Project.open(project.root)


def test_project_file_copy_is_independent(project: Project, tmp_path: Path) -> None:
    populate(project)
    project.save()
    shutil.copytree(project.root, tmp_path / "copy")
    assert len(Project.open(tmp_path / "copy").features) == 6
