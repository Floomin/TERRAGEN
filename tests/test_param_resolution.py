from __future__ import annotations

import itertools

import pytest
from pydantic import ValidationError
from shapely.geometry import LineString, Point

from conftest import square
from terragen.core.constraints.models import Peak, River, Zone
from terragen.core.constraints.params import DEFAULT_PARAMETERS, Parameters
from terragen.core.constraints.resolution import resolve_at, resolve_for

G = Parameters(ruggedness=0.2, amplitude_m=500.0)


def test_global_only() -> None:
    peak = Peak(geometry=Point(1, 1))
    assert resolve_for(peak, G, []) == G


def test_zone_overrides_global_and_object_overrides_zone() -> None:
    zone = Zone(geometry=square(0, 0), params={"ruggedness": 0.6, "roughness": 0.1})
    plain = Peak(geometry=Point(5, 5))
    own = Peak(geometry=Point(5, 5), params={"ruggedness": 0.95})
    outside = Peak(geometry=Point(50, 50))

    r_plain = resolve_for(plain, G, [zone])
    assert (r_plain.ruggedness, r_plain.roughness, r_plain.amplitude_m) == (0.6, 0.1, 500.0)
    assert resolve_for(own, G, [zone]).ruggedness == 0.95
    assert resolve_for(own, G, [zone]).roughness == 0.1  # zone value still applies
    assert resolve_for(outside, G, [zone]) == G


def test_zone_boundary_is_covered() -> None:
    zone = Zone(geometry=square(0, 0), params={"ruggedness": 0.7})
    assert resolve_at(Point(0, 5), G, [zone]).ruggedness == 0.7
    assert resolve_at(Point(10.01, 5), G, [zone]).ruggedness == 0.2


def test_overlapping_zones_priority_then_id_independent_of_input_order() -> None:
    low = Zone(id="a", geometry=square(0, 0), priority=0, params={"ruggedness": 0.1})
    high = Zone(id="b", geometry=square(0, 0), priority=5, params={"ruggedness": 0.9})
    tie_x = Zone(id="x", geometry=square(0, 0), priority=7, params={"roughness": 0.3})
    tie_y = Zone(id="y", geometry=square(0, 0), priority=7, params={"roughness": 0.8})
    zones = [low, high, tie_x, tie_y]
    results = {resolve_at(Point(5, 5), G, list(perm)) for perm in itertools.permutations(zones)}
    assert len(results) == 1
    result = results.pop()
    assert result.ruggedness == 0.9  # priority 5 beats 0 (7-priority zones don't set it)
    assert result.roughness == 0.8  # tie at 7 -> larger id wins


def test_line_uses_reference_point_on_line() -> None:
    zone = Zone(geometry=square(0, 0, 100), params={"erosion_strength": 0.9})
    river = River(geometry=LineString([(1, 1), (2, 2)]))
    assert resolve_for(river, G, [zone]).erosion_strength == 0.9


def test_overrides_validated_at_construction() -> None:
    with pytest.raises(ValidationError):
        Zone(geometry=square(0, 0), params={"amplitude_m": -1})
    with pytest.raises(ValidationError):
        Zone(geometry=square(0, 0), params={"typo_key": 1})


def test_override_values_are_normalised() -> None:
    zone = Zone(geometry=square(0, 0), params={"ruggedness": "0.5"})
    assert zone.params == {"ruggedness": 0.5}


def test_peak_tolerance_comes_from_hierarchy() -> None:
    assert DEFAULT_PARAMETERS.peak_tolerance_m == 1.0
    zone = Zone(geometry=square(0, 0), params={"peak_tolerance_m": 5.0})
    tight = Peak(geometry=Point(5, 5), params={"peak_tolerance_m": 0.1})
    loose = Peak(geometry=Point(6, 6))
    assert resolve_for(tight, G, [zone]).peak_tolerance_m == 0.1
    assert resolve_for(loose, G, [zone]).peak_tolerance_m == 5.0
