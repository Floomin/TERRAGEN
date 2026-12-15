from __future__ import annotations

import json

import pytest
from pydantic import ValidationError
from shapely.geometry import LineString, MultiPoint, Point, Polygon

from terragen.core.constraints.models import (
    FEATURE_MODELS,
    Flag,
    Lake,
    Peak,
    PeakKind,
    River,
    Zone,
)


def test_defaults_are_soft_manual_unpinned() -> None:
    p = Peak(geometry=Point(1, 2))
    assert p.flag is Flag.SOFT
    assert p.manual and not p.pinned
    assert len(p.id) == 32
    assert p.peak_type is PeakKind.PEAK


def test_hard_peak_requires_elevation() -> None:
    with pytest.raises(ValidationError, match="hard peak requires elevation"):
        Peak(geometry=Point(0, 0), flag=Flag.HARD)
    assert Peak(geometry=Point(0, 0), flag=Flag.HARD, elevation_m=10).elevation_m == 10


def test_with_changes_revalidates() -> None:
    soft = Peak(geometry=Point(0, 0))
    with pytest.raises(ValidationError):
        soft.with_changes(flag=Flag.HARD)
    hard = soft.with_changes(flag=Flag.HARD, elevation_m=5.0)
    assert hard.id == soft.id and hard.flag is Flag.HARD


def test_models_are_frozen() -> None:
    p = Peak(geometry=Point(0, 0))
    with pytest.raises(ValidationError):
        p.name = "x"  # type: ignore[misc]


@pytest.mark.parametrize(
    ("model", "geom", "match"),
    [
        (Peak, Point(), "empty"),
        (Peak, LineString([(0, 0), (1, 1)]), "expected Point"),
        (Peak, MultiPoint([(0, 0), (1, 1)]), "expected Point"),
        (Peak, Point(0, 0, 5), "Z coordinates"),
        (Peak, Point(float("nan"), 1), r"empty|non-finite"),
        (Peak, Point(float("inf"), 1), "non-finite"),
        (River, LineString([(0, 0), (0, 0)]), "zero length"),
        (River, Polygon([(0, 0), (1, 0), (1, 1)]), "expected LineString"),
        (Lake, Polygon([(0, 0), (2, 2), (2, 0), (0, 2)]), "invalid polygon"),
        (Lake, Polygon(), "empty"),
        (Zone, Point(0, 0), "expected Polygon"),
    ],
)
def test_geometry_validation(model: type, geom: object, match: str) -> None:
    with pytest.raises(ValidationError, match=match):
        model(geometry=geom)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"influence_radius_m": 0},
        {"influence_radius_m": -5},
        {"steepness": 0},
        {"elevation_m": float("nan")},
        {"elevation_m": float("inf")},
        {"id": "bad id!"},
        {"id": ""},
        {"attrs": {"": 1}},
        {"params": {"nope": 1}},
        {"params": {"ruggedness": 2}},
        {"unknown_field": 1},
    ],
)
def test_peak_field_validation(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Peak(geometry=Point(0, 0), **kwargs)


def test_river_and_lake_fields() -> None:
    with pytest.raises(ValidationError):
        River(geometry=LineString([(0, 0), (1, 1)]), stream_order=0)
    with pytest.raises(ValidationError):
        River(geometry=LineString([(0, 0), (1, 1)]), width_m=-1)
    lake = Lake(geometry=Polygon([(0, 0), (1, 0), (1, 1)]), flag=Flag.HARD)  # level optional
    assert lake.water_level_m is None


def test_geometry_input_forms_and_json_roundtrip() -> None:
    from_geojson = Peak(geometry={"type": "Point", "coordinates": [10.5, 20.25]})
    from_wkb = Peak(geometry=Point(10.5, 20.25).wkb_hex)
    from_bytes = Peak(geometry=Point(10.5, 20.25).wkb)
    assert from_geojson.geometry.equals_exact(from_wkb.geometry, 0)
    assert from_bytes.geometry.equals_exact(from_wkb.geometry, 0)
    dumped = json.loads(from_wkb.model_dump_json())
    assert dumped["geometry"] == {"type": "Point", "coordinates": [10.5, 20.25]}
    again = Peak.model_validate_json(from_wkb.model_dump_json())
    assert again == from_wkb


def test_python_dump_keeps_shapely_objects() -> None:
    p = Peak(geometry=Point(1, 2))
    assert p.model_dump()["geometry"] is p.geometry


def test_bad_geometry_input() -> None:
    with pytest.raises(ValidationError, match=r"cannot parse|unsupported"):
        Peak(geometry="not wkb")
    with pytest.raises(ValidationError, match="unsupported"):
        Peak(geometry=42)


def test_kind_registry_matches_models() -> None:
    for kind, model in FEATURE_MODELS.items():
        assert model.model_fields["kind"].default == kind
