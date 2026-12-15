"""Project folder: create / open / save (FR-1..FR-3).

Layout::

    <root>/project.gpkg   vector layers + attribute tables (metadata now; history, graph, log later)
    <root>/rasters/  cache/  exports/

Constraint geometries are stored in the *project CRS* (what the user sees).  The core
computes in ``working_crs`` (metric); reprojection between the two is added in S1.2.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pyproj import CRS

from terragen.core.constraints.models import Feature, Zone
from terragen.core.constraints.params import DEFAULT_PARAMETERS, Parameters
from terragen.core.constraints.resolution import resolve_for
from terragen.core.io import gpkg_store, migrations
from terragen.core.io.errors import ProjectError, ProjectFormatError, ProjectSaveError

PROJECT_FILE = "project.gpkg"
SUBDIRS = ("rasters", "cache", "exports")

F = TypeVar("F", bound=Feature)


def normalize_crs(value: str) -> str:
    """Return ``'AUTH:CODE'`` when the CRS has an authority code, else WKT2."""
    crs = CRS.from_user_input(value)
    authority = crs.to_authority(min_confidence=100)
    return f"{authority[0]}:{authority[1]}" if authority else str(crs.to_wkt())


def is_metric_projected(value: str) -> bool:
    crs = CRS.from_user_input(value)
    return bool(crs.is_projected) and all(a.unit_name == "metre" for a in crs.axis_info[:2])


class ProjectMeta(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str = Field(min_length=1, max_length=200)
    seed: int = Field(ge=0, lt=2**64)
    crs: str
    working_crs: str

    @field_validator("crs", "working_crs")
    @classmethod
    def _normalise(cls, value: str) -> str:
        try:
            return normalize_crs(value)
        except Exception as exc:
            raise ValueError(f"unknown CRS {value!r}: {exc}") from exc

    @field_validator("working_crs")
    @classmethod
    def _metric(cls, value: str) -> str:
        if not is_metric_projected(value):
            raise ValueError("working_crs must be a projected CRS with metre units")
        return value


class Project:
    """In-memory project state plus persistence.  Mutations are not saved until ``save()``."""

    def __init__(
        self,
        root: Path,
        meta: ProjectMeta,
        global_params: Parameters,
        features: Iterable[Feature] = (),
    ) -> None:
        self.root = root
        self.meta = meta
        self.global_params = global_params
        self._features: dict[str, Feature] = {}
        for feature in features:
            self.add(feature)

    # --- paths ---------------------------------------------------------------

    @property
    def gpkg_path(self) -> Path:
        return self.root / PROJECT_FILE

    # --- feature access --------------------------------------------------------

    @property
    def features(self) -> list[Feature]:
        return list(self._features.values())

    def get(self, feature_id: str) -> Feature:
        try:
            return self._features[feature_id]
        except KeyError:
            raise KeyError(f"no feature with id {feature_id!r}") from None

    def of_type(self, model: type[F]) -> list[F]:
        return [f for f in self._features.values() if isinstance(f, model)]

    def add(self, feature: Feature) -> None:
        if feature.id in self._features:
            raise ValueError(f"duplicate feature id {feature.id!r}")
        self._features[feature.id] = feature

    def update(self, feature: Feature) -> None:
        old = self.get(feature.id)
        if type(old) is not type(feature):
            raise ValueError(f"cannot change kind of {feature.id!r}: {old.kind} -> {feature.kind}")
        self._features[feature.id] = feature

    def remove(self, feature_id: str) -> Feature:
        feature = self.get(feature_id)
        del self._features[feature_id]
        return feature

    def effective_parameters(self, feature: Feature) -> Parameters:
        return resolve_for(feature, self.global_params, self.of_type(Zone))

    # --- lifecycle -------------------------------------------------------------

    @classmethod
    def create(
        cls,
        root: str | Path,
        *,
        name: str,
        seed: int,
        crs: str,
        working_crs: str | None = None,
        global_params: Parameters | None = None,
    ) -> Project:
        root = Path(root)
        gpkg = root / PROJECT_FILE
        if gpkg.exists():
            raise ProjectError(f"project already exists: {gpkg}")
        crs_norm = normalize_crs(crs)
        if working_crs is None:
            if not is_metric_projected(crs_norm):
                raise ValueError("working_crs is required when crs is not a projected metric CRS")
            working_crs = crs_norm
        meta = ProjectMeta(name=name, seed=seed, crs=crs_norm, working_crs=working_crs)
        project = cls(root, meta, global_params or DEFAULT_PARAMETERS)

        root.mkdir(parents=True, exist_ok=True)
        for sub in SUBDIRS:
            (root / sub).mkdir(exist_ok=True)
        try:
            gpkg_store.write_layers(gpkg, meta.crs, [])  # creates the file with empty layers
            with closing(sqlite3.connect(gpkg)) as conn, conn:
                gpkg_store.init_meta_table(conn)
                gpkg_store.write_meta(conn, project._meta_rows())
        except Exception:
            _remove_sqlite_files(gpkg)
            raise
        return project

    @classmethod
    def open(cls, root: str | Path) -> Project:
        root = Path(root)
        gpkg = root / PROJECT_FILE
        if not gpkg.is_file():
            raise ProjectError(f"{PROJECT_FILE} not found in {root}")
        rows = gpkg_store.read_meta(gpkg)
        version = _int(rows, "format_version")
        if version > migrations.CURRENT_FORMAT_VERSION:
            raise ProjectFormatError(
                f"project format {version} is newer than supported "
                f"{migrations.CURRENT_FORMAT_VERSION}; update TerraGen"
            )
        if version < migrations.CURRENT_FORMAT_VERSION:
            migrations.upgrade(gpkg, version)
            rows = gpkg_store.read_meta(gpkg)
        try:
            meta = ProjectMeta(
                name=rows["name"],
                seed=_int(rows, "seed"),
                crs=rows["crs"],
                working_crs=rows["working_crs"],
            )
            params = Parameters.model_validate_json(rows["global_params"])
        except (KeyError, ValidationError) as exc:
            raise ProjectFormatError(f"invalid project metadata: {exc}") from exc
        for sub in SUBDIRS:
            (root / sub).mkdir(exist_ok=True)
        return cls(root, meta, params, gpkg_store.read_features(gpkg))

    def save(self) -> None:
        """Atomically write the whole state: work on a copy, then ``os.replace``.

        On Windows the replace fails if another program (e.g. QGIS) holds the file open;
        that surfaces as ``ProjectSaveError`` and the old file stays intact.
        """
        final = self.gpkg_path
        tmp = final.with_suffix(".saving.gpkg")  # keep the .gpkg extension for GDAL
        try:
            shutil.copy2(final, tmp)
            gpkg_store.write_layers(tmp, self.meta.crs, self.features)
            with closing(sqlite3.connect(tmp)) as conn, conn:
                gpkg_store.write_meta(conn, self._meta_rows())
            os.replace(tmp, final)
        except Exception as exc:
            _remove_sqlite_files(tmp)
            raise ProjectSaveError(f"saving failed, previous file kept: {exc}") from exc

    # --- internals -------------------------------------------------------------

    def _meta_rows(self) -> dict[str, str]:
        return {
            "format_version": str(migrations.CURRENT_FORMAT_VERSION),
            "name": self.meta.name,
            "seed": str(self.meta.seed),
            "crs": self.meta.crs,
            "working_crs": self.meta.working_crs,
            "global_params": self.global_params.model_dump_json(),
        }


def _int(rows: dict[str, str], key: str) -> int:
    try:
        return int(rows[key])
    except (KeyError, ValueError) as exc:
        raise ProjectFormatError(f"metadata key {key!r} missing or not an integer") from exc


def _remove_sqlite_files(path: Path) -> None:
    for suffix in ("", "-wal", "-shm", "-journal"):
        Path(str(path) + suffix).unlink(missing_ok=True)
