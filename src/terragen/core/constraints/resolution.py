"""Effective parameter resolution: global -> zone -> object, local overrides general."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from shapely.geometry import Point
from shapely.geometry.base import BaseGeometry

from terragen.core.constraints.models import Feature, Zone
from terragen.core.constraints.params import Parameters, apply_overrides


def reference_point(geometry: BaseGeometry) -> Point:
    """A point guaranteed to lie on/in the geometry (the point itself for Points)."""
    if isinstance(geometry, Point):
        return geometry
    point: Point = geometry.representative_point()
    return point


def _zone_overrides_at(point: Point, zones: Iterable[Zone]) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    # Ascending (priority, id): later entries win, so the highest priority wins and
    # ties are resolved deterministically regardless of input order.
    for zone in sorted(zones, key=lambda z: (z.priority, z.id)):
        if zone.geometry.covers(point):
            merged.update(zone.params)
    return merged


def resolve_at(point: Point, global_params: Parameters, zones: Iterable[Zone]) -> Parameters:
    """Parameters in force at ``point`` (global, then covering zones)."""
    return apply_overrides(global_params, _zone_overrides_at(point, zones))


def resolve_for(feature: Feature, global_params: Parameters, zones: Iterable[Zone]) -> Parameters:
    """Effective parameters of one object: global, zones at its reference point, own overrides.

    Limitation: a line or polygon crossing several zones is resolved at a single
    representative point.  Per-cell resolution for rasters uses ``resolve_at``.
    """
    merged = _zone_overrides_at(reference_point(feature.geometry), zones)
    merged.update(feature.params)
    return apply_overrides(global_params, merged)
