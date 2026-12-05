"""Python-порт квадродерева из services/api/internal/quadtree.

Хэши обязаны совпадать с Go-версией: это проверяют общие тестовые векторы
в tests/test_quadtree.py. Семантика символов как в исходном Nearby:
a — верхний левый, b — верхний правый, c — нижний левый, d — нижний правый.
"""
from __future__ import annotations

import math
from dataclasses import dataclass

MAX_PRECISION = 24
CELL_PRECISION = 12   # точность хранения событий в БД (~10 × 11 м)
BURST_PRECISION = 7   # ячейки для поиска всплесков (~320 × 350 м)


@dataclass(frozen=True)
class Bounds:
    min_lat: float
    min_lon: float
    max_lat: float
    max_lon: float

    def contains(self, lat: float, lon: float) -> bool:
        return self.min_lat <= lat <= self.max_lat and self.min_lon <= lon <= self.max_lon


ALMATY = Bounds(min_lat=43.05, min_lon=76.70, max_lat=43.45, max_lon=77.20)


class OutsideError(ValueError):
    pass


def _clamp(f: float, n: int) -> int:
    if f >= n:
        f = n - 1
    if f < 0:
        f = 0
    return int(f)


def cell(lat: float, lon: float, precision: int, b: Bounds = ALMATY) -> tuple[int, int]:
    if not 1 <= precision <= MAX_PRECISION:
        raise ValueError(f"precision {precision} out of range 1..{MAX_PRECISION}")
    if not b.contains(lat, lon):
        raise OutsideError(f"point ({lat}, {lon}) is outside bounds")
    n = 1 << precision
    fx = (lon - b.min_lon) / (b.max_lon - b.min_lon) * n
    fy = (lat - b.min_lat) / (b.max_lat - b.min_lat) * n
    return _clamp(fx, n), _clamp(fy, n)


def hash_from_cell(x: int, y: int, precision: int) -> str:
    out = []
    for i in range(precision):
        shift = precision - 1 - i
        right = (x >> shift) & 1
        up = (y >> shift) & 1
        out.append("a" if up and not right else "b" if up else "c" if not right else "d")
    return "".join(out)


def encode(lat: float, lon: float, precision: int = CELL_PRECISION, b: Bounds = ALMATY) -> str:
    x, y = cell(lat, lon, precision, b)
    return hash_from_cell(x, y, precision)


def cell_from_hash(h: str) -> tuple[int, int]:
    if not 0 < len(h) <= MAX_PRECISION:
        raise ValueError(f"bad hash length {len(h)}")
    x = y = 0
    for ch in h:
        x <<= 1
        y <<= 1
        if ch == "a":
            y |= 1
        elif ch == "b":
            x |= 1
            y |= 1
        elif ch == "d":
            x |= 1
        elif ch != "c":
            raise ValueError(f"bad symbol {ch!r} in hash")
    return x, y


def decode(h: str, b: Bounds = ALMATY) -> Bounds:
    x, y = cell_from_hash(h)
    n = 1 << len(h)
    w = (b.max_lon - b.min_lon) / n
    hh = (b.max_lat - b.min_lat) / n
    return Bounds(
        min_lat=b.min_lat + y * hh,
        min_lon=b.min_lon + x * w,
        max_lat=b.min_lat + (y + 1) * hh,
        max_lon=b.min_lon + (x + 1) * w,
    )


def center(h: str, b: Bounds = ALMATY) -> tuple[float, float]:
    c = decode(h, b)
    return (c.min_lat + c.max_lat) / 2, (c.min_lon + c.max_lon) / 2


def neighbours(h: str) -> list[str]:
    x, y = cell_from_hash(h)
    p = len(h)
    n = 1 << p
    out = []
    for dy in (1, 0, -1):
        for dx in (-1, 0, 1):
            if dx == 0 and dy == 0:
                continue
            nx, ny = x + dx, y + dy
            if 0 <= nx < n and 0 <= ny < n:
                out.append(hash_from_cell(nx, ny, p))
    return out


def block(h: str) -> list[str]:
    """Ячейка и её соседи: блок кандидатов для дедупликации."""
    return [h, *neighbours(h)]


def precision_for_radius(radius_m: float, b: Bounds = ALMATY) -> int:
    m_per_deg = 111_320.0
    mid = math.radians((b.min_lat + b.max_lat) / 2)
    side = min((b.max_lat - b.min_lat) * m_per_deg, (b.max_lon - b.min_lon) * m_per_deg * math.cos(mid))
    p = 1
    while p < MAX_PRECISION and side / (1 << (p + 1)) >= radius_m:
        p += 1
    return p
