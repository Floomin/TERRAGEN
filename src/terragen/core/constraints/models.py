"""Constraint and zone models (FR-7, FR-25, FR-27, FR-32).

Class tree::

    Feature            id, name, geometry, pinned/manual, attrs, params
    ├── Zone           polygon with parameter overrides (not a constraint itself)
    └── Constraint     + hard|soft flag
        ├── Peak       Point
        ├── River      LineString (drawn source -> mouth)
        └── Lake       Polygon

Models are immutable; use ``with_changes`` to get a re-validated modified copy
(this is also what a future undo/redo event log will snapshot).
Geometry is a Shapely object in the *project CRS*; it serialises to GeoJSON in JSON
mode and stays a Shapely object in Python mode.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, ClassVar, Literal, Self

import numpy as np
import shapely
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    InstanceOf,
    JsonValue,
    PlainSerializer,
    StringConstraints,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from shapely.geometry import LineString, Point, Polygon, shape
from shapely.geometry.base import BaseGeometry
from shapely.validation import explain_validity

from terragen.core.constraints.params import ParamOverrides


def _coerce_geometry(value: Any) -> Any:
    """Accept Shapely objects, WKB (bytes or hex str) and GeoJSON-like mappings."""
    if isinstance(value, BaseGeometry):
        return value
    try:
        if isinstance(value, bytes | bytearray):
            return shapely.from_wkb(bytes(value))
        if isinstance(value, str):
            return shapely.from_wkb(value)
        if isinstance(value, Mapping):
            return shape(dict(value))
    except Exception as exc:
        raise ValueError(f"cannot parse geometry: {exc}") from exc
    raise ValueError(f"unsupported geometry input: {type(value).__name__}")


def _geometry_to_geojson(geometry: BaseGeometry) -> dict[str, Any]:
    result: dict[str, Any] = json.loads(shapely.to_geojson(geometry))
    return result


Geometry = Annotated[
    InstanceOf[BaseGeometry],
    BeforeValidator(_coerce_geometry),
    PlainSerializer(_geometry_to_geojson, return_type=dict[str, Any], when_used="json"),
    WithJsonSchema({"type": "object", "title": "GeoJSON geometry"}),
]

FeatureId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{1,64}$")]


def _new_id() -> str:
    return uuid.uuid4().hex


def check_geometry(geometry: BaseGeometry, expected: type[BaseGeometry]) -> None:
    """Raise ``ValueError`` unless ``geometry`` is a usable 2D geometry of ``expected`` type."""
    if not isinstance(geometry, expected):
        raise ValueError(f"expected {expected.__name__}, got {geometry.geom_type}")
    if geometry.is_empty:
        raise ValueError("geometry is empty")
    if geometry.has_z:
        raise ValueError("Z coordinates are not supported (2D only); use an elevation attribute")
    if not np.isfinite(shapely.get_coordinates(geometry)).all():
        raise ValueError("geometry has non-finite coordinates")
    if isinstance(geometry, Polygon) and not geometry.is_valid:
        raise ValueError(f"invalid polygon: {explain_validity(geometry)}")
    if isinstance(geometry, LineString) and geometry.length == 0:
        raise ValueError("line has zero length")


class Flag(StrEnum):
    HARD = "hard"
    SOFT = "soft"


class PeakKind(StrEnum):
    PEAK = "peak"
    PLATEAU = "plateau"
    SADDLE = "saddle"


class Feature(BaseModel):
    """Common base: identity, geometry, provenance flags and extensible attributes."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)

    geometry_type: ClassVar[type[BaseGeometry]] = BaseGeometry

    kind: str
    id: FeatureId = Field(default_factory=_new_id)
    name: str | None = Field(default=None, max_length=200)
    geometry: Geometry
    # pinned: user froze the object; manual: geometry/attributes were set or edited by hand.
    # Both keep the object binding on regeneration (FR-27).
    pinned: bool = False
    manual: bool = True
    attrs: dict[str, JsonValue] = Field(default_factory=dict)  # FR-32, free-form for now
    params: ParamOverrides = Field(default_factory=dict)  # object-level overrides (FR-25)

    @field_validator("geometry")
    @classmethod
    def _check_geometry(cls, value: BaseGeometry) -> BaseGeometry:
        check_geometry(value, cls.geometry_type)
        return value

    @field_validator("attrs")
    @classmethod
    def _check_attrs(cls, value: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if any(not key for key in value):
            raise ValueError("attribute names must be non-empty")
        return value

    def with_changes(self, **changes: Any) -> Self:
        """Return a re-validated copy with ``changes`` applied."""
        data = {name: getattr(self, name) for name in type(self).model_fields}
        data.update(changes)
        return type(self).model_validate(data)


class Constraint(Feature):
    """A user element the generator must honour; ``flag`` says how strictly."""

    flag: Flag = Flag.SOFT


class Peak(Constraint):
    geometry_type: ClassVar[type[BaseGeometry]] = Point

    kind: Literal["peak"] = "peak"
    elevation_m: float | None = None
    peak_type: PeakKind = PeakKind.PEAK
    influence_radius_m: float | None = Field(default=None, gt=0)
    steepness: float | None = Field(default=None, gt=0)  # relative, dimensionless

    @model_validator(mode="after")
    def _hard_needs_elevation(self) -> Self:
        if self.flag is Flag.HARD and self.elevation_m is None:
            raise ValueError("a hard peak requires elevation_m")
        return self


class River(Constraint):
    geometry_type: ClassVar[type[BaseGeometry]] = LineString

    kind: Literal["river"] = "river"
    width_m: float | None = Field(default=None, gt=0)
    stream_order: int | None = Field(default=None, ge=1)  # Strahler
    direction_known: bool = True  # True: vertex order is source -> mouth


class Lake(Constraint):
    geometry_type: ClassVar[type[BaseGeometry]] = Polygon

    kind: Literal["lake"] = "lake"
    water_level_m: float | None = None


class Zone(Feature):
    """Polygon carrying parameter overrides for everything inside it."""

    geometry_type: ClassVar[type[BaseGeometry]] = Polygon

    kind: Literal["zone"] = "zone"
    priority: int = 0  # higher wins where zones overlap; ties broken by id


FEATURE_MODELS: dict[str, type[Feature]] = {
    "peak": Peak,
    "river": River,
    "lake": Lake,
    "zone": Zone,
}
