"""GeoPackage persistence helpers.

* Spatial layers (peaks, rivers, lakes, zones) are written/read with pyogrio only.
  Whole layers are replaced on save; per-row updates are deliberately avoided because
  GDAL-created spatial indexes use triggers that need GDAL's ST_* SQL functions,
  which plain ``sqlite3`` does not provide.
* Non-spatial tables (project metadata now; history/graph/log later) are plain SQLite
  tables registered in ``gpkg_contents`` with ``data_type = 'attributes'`` (GeoPackage
  core), so GDAL/QGIS list them and GDAL never has to guess.
"""

from __future__ import annotations

import json
import math
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pyogrio
from pydantic import ValidationError

from terragen.core.constraints.models import Feature, Lake, Peak, River, Zone
from terragen.core.io.errors import ProjectFormatError

META_TABLE = "terragen_meta"
_JSON_COLUMNS = ("attrs", "params")


@dataclass(frozen=True)
class LayerSpec:
    layer: str
    geometry_type: str
    model: type[Feature]
    floats: tuple[str, ...] = ()
    ints: tuple[str, ...] = ()
    bools: tuple[str, ...] = ("pinned", "manual")

    @property
    def columns(self) -> tuple[str, ...]:
        return tuple(n for n in self.model.model_fields if n not in ("geometry", "kind"))


SPECS: dict[str, LayerSpec] = {
    "peak": LayerSpec(
        "peaks", "Point", Peak, floats=("elevation_m", "influence_radius_m", "steepness")
    ),
    "river": LayerSpec(
        "rivers",
        "LineString",
        River,
        floats=("width_m",),
        ints=("stream_order",),
        bools=("pinned", "manual", "direction_known"),
    ),
    "lake": LayerSpec("lakes", "Polygon", Lake, floats=("water_level_m",)),
    "zone": LayerSpec("zones", "Polygon", Zone, ints=("priority",)),
}


def _column(values: list[Any], name: str, spec: LayerSpec) -> Any:
    if name in spec.bools:
        return np.array(values, dtype=bool)
    if name in spec.floats or name in spec.ints:
        # NULL <-> NaN; nullable ints travel as float and are coerced back on read.
        return np.array([math.nan if v is None else v for v in values], dtype=np.float64)
    out = np.empty(len(values), dtype=object)
    out[:] = values
    return out


def _row(feature: Feature, spec: LayerSpec) -> dict[str, Any]:
    data = feature.model_dump(mode="json", exclude={"geometry", "kind"})
    for col in _JSON_COLUMNS:
        data[col] = json.dumps(data[col], sort_keys=True, ensure_ascii=False)
    return {col: data[col] for col in spec.columns}


def _frame(features: Sequence[Feature], spec: LayerSpec, crs: str) -> Any:
    rows = [_row(f, spec) for f in features]
    data = {c: _column([r[c] for r in rows], c, spec) for c in spec.columns}
    geometry = gpd.GeoSeries([f.geometry for f in features], crs=crs)
    return gpd.GeoDataFrame(data, geometry=geometry)


def write_layers(path: Path, crs: str, features: Sequence[Feature]) -> None:
    """Create or replace all four feature layers in ``path`` (empty layers included)."""
    for spec in SPECS.values():
        mine = [f for f in features if isinstance(f, spec.model)]
        pyogrio.write_dataframe(
            _frame(mine, spec, crs),
            path,
            layer=spec.layer,
            driver="GPKG",
            geometry_type=spec.geometry_type,
            promote_to_multi=False,
        )


def _clean(value: Any) -> Any:
    if isinstance(value, np.generic):
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    return value


def read_features(path: Path) -> list[Feature]:
    layers = {str(name) for name, _ in pyogrio.list_layers(path)}
    out: list[Feature] = []
    for spec in SPECS.values():
        if spec.layer not in layers:
            raise ProjectFormatError(f"layer '{spec.layer}' is missing in {path.name}")
        frame = pyogrio.read_dataframe(path, layer=spec.layer)
        geom_name = frame.geometry.name
        attributes = frame.drop(columns=geom_name).to_dict("records")
        for record, geometry in zip(attributes, frame.geometry, strict=True):
            data = {k: _clean(v) for k, v in record.items() if k in spec.columns}
            for col in _JSON_COLUMNS:
                raw = data.get(col)
                data[col] = json.loads(raw) if isinstance(raw, str) else {}
            try:
                out.append(spec.model.model_validate({**data, "geometry": geometry}))
            except ValidationError as exc:
                raise ProjectFormatError(
                    f"invalid row in layer '{spec.layer}' (id={data.get('id')!r}): {exc}"
                ) from exc
    return out


# --- non-spatial attribute tables -------------------------------------------------


def init_meta_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        f"CREATE TABLE IF NOT EXISTS {META_TABLE} ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "key TEXT NOT NULL UNIQUE, value TEXT NOT NULL)"
    )
    conn.execute(
        "INSERT OR IGNORE INTO gpkg_contents (table_name, data_type, identifier, description) "
        "VALUES (?, 'attributes', ?, 'TerraGen project metadata')",
        (META_TABLE, META_TABLE),
    )


def write_meta(conn: sqlite3.Connection, rows: Mapping[str, str]) -> None:
    conn.executemany(
        f"INSERT INTO {META_TABLE} (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        list(rows.items()),
    )


def read_meta(path: Path) -> dict[str, str]:
    try:
        with closing(sqlite3.connect(path)) as conn:
            rows = conn.execute(f"SELECT key, value FROM {META_TABLE}").fetchall()
    except sqlite3.DatabaseError as exc:
        raise ProjectFormatError(f"{path.name} is not a TerraGen project: {exc}") from exc
    return {str(k): str(v) for k, v in rows}
