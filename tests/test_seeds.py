import pytest

from terragen.seeds import tile_seed


def test_deterministic() -> None:
    assert tile_seed(42, "terrain", 2, (3, 5)) == tile_seed(42, "terrain", 2, (3, 5))


@pytest.mark.parametrize(
    "other",
    [
        (43, "terrain", 2, (3, 5)),
        (42, "hydrology", 2, (3, 5)),
        (42, "terrain", 3, (3, 5)),
        (42, "terrain", 2, (5, 3)),
    ],
)
def test_sensitive_to_each_component(other: tuple[int, str, int, tuple[int, int]]) -> None:
    assert tile_seed(42, "terrain", 2, (3, 5)) != tile_seed(*other)


def test_rejects_bad_input() -> None:
    with pytest.raises(ValueError):
        tile_seed(1, "terrain", -1, (0, 0))
