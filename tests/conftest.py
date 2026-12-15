from __future__ import annotations

from pathlib import Path

import pytest
from shapely.geometry import LineString, Point, Polygon

from terragen.core.constraints.models import Flag, Lake, Peak, River, Zone
from terragen.core.io.project import Project


def square(x: float, y: float, size: float = 10.0) -> Polygon:
    return Polygon([(x, y), (x + size, y), (x + size, y + size), (x, y + size)])


@pytest.fixture
def project(tmp_path: Path) -> Project:
    return Project.create(tmp_path / "proj", name="demo", seed=42, crs="EPSG:32636")


def populate(project: Project) -> None:
    project.add(
        Peak(
            id="p1",
            geometry=Point(5, 5),
            flag=Flag.HARD,
            elevation_m=1234.5,
            influence_radius_m=800.0,
            name="Alpha",
            pinned=True,
            attrs={"note": "main", "tags": ["a", "b"]},
            params={"ruggedness": 0.9},
        )
    )
    project.add(Peak(id="p2", geometry=Point(50, 50)))  # soft, no elevation
    project.add(
        River(
            id="r1",
            geometry=LineString([(0, 0), (5, 5), (10, 3)]),
            stream_order=2,
            width_m=12.5,
            flag=Flag.HARD,
        )
    )
    project.add(River(id="r2", geometry=LineString([(20, 20), (30, 30)]), direction_known=False))
    project.add(Lake(id="l1", geometry=square(100, 100), water_level_m=310.0, flag=Flag.HARD))
    project.add(
        Zone(id="z1", geometry=square(0, 0, 20), priority=1, params={"amplitude_m": 2500.0})
    )
