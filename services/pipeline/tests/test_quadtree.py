import pytest

from nearby_pipeline import quadtree as qt

# Те же векторы, что в services/api/internal/quadtree/quadtree_test.go
VECTORS = [
    (43.25, 76.95, 3, "bcc"),
    (43.45, 76.70, 4, "aaaa"),
    (43.05, 77.20, 4, "dddd"),
    (43.05, 76.70, 2, "cc"),
    (43.2587, 76.9535, 6, "bcccca"),
    (43.2382, 76.9453, 12, "cbbbbdcddaab"),
]


@pytest.mark.parametrize("lat,lon,p,want", VECTORS)
def test_encode_matches_go(lat, lon, p, want):
    assert qt.encode(lat, lon, p) == want


def test_decode_contains_point():
    lat, lon = 43.2382, 76.9453
    for p in range(1, 17):
        b = qt.decode(qt.encode(lat, lon, p))
        assert b.min_lat <= lat <= b.max_lat and b.min_lon <= lon <= b.max_lon


def test_neighbours():
    assert sorted(qt.neighbours("cb")) == ["ac", "ad", "bc", "ca", "cc", "cd", "da", "dc"]
    assert len(qt.neighbours("aa")) == 3
    assert len(qt.neighbours("ab")) == 5


def test_prefix_and_block():
    h12 = qt.encode(43.2333, 76.9767, 12)
    assert h12.startswith(qt.encode(43.2333, 76.9767, 7))
    assert len(qt.block(h12[:6])) == 9


def test_outside():
    with pytest.raises(qt.OutsideError):
        qt.encode(51.16, 71.47)


def test_precision_for_radius():
    p = qt.precision_for_radius(500)
    b = qt.decode("c" * p)
    assert (b.max_lat - b.min_lat) * 111_320 >= 500
