"""Гибридное геокодирование нечётких описаний мест Алматы с оценкой уверенности.

Каскад от точного к грубому:
1. локальный газетир (площадки и ориентиры с синонимами, pg_trgm);
2. Photon и Nominatim (оба на данных OpenStreetMap) с ограничением области
   Алматы — для названий площадок и адресов;
3. перекрёстки: пересечение геометрий двух улиц из OSM;
4. ориентиры и дословное описание места.

Уверенность: conf = w_src · s_match · exp(-d_cand / σ), где w_src — априорная
точность шага, s_match — сходство строки, d_cand — разброс между
кандидатами в метрах, σ = 500 м.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from dataclasses import dataclass
from functools import lru_cache

import httpx
import psycopg

from . import streets
from .config import settings
from .models import ExtractedEvent
from .quadtree import ALMATY

log = logging.getLogger(__name__)

SIGMA_M = 500.0

# Априорная точность и базовый радиус неопределённости каждого шага каскада.
METHODS = {
    "gazetteer_venue": (0.95, 30.0),
    "nominatim_address": (0.90, 40.0),
    "photon_address": (0.85, 50.0),
    "photon_venue": (0.80, 60.0),
    "intersection": (0.85, 60.0),
    "gazetteer_landmark": (0.80, 150.0),
    "nominatim_venue": (0.75, 80.0),
    "nominatim_landmark": (0.60, 250.0),
    "nominatim_place_text": (0.50, 400.0),
}


@dataclass
class Candidate:
    lat: float
    lon: float
    method: str
    s_match: float
    place_id: int | None = None
    label: str | None = None

    @property
    def prior(self) -> float:
        return METHODS[self.method][0] * self.s_match


@dataclass
class GeoResult:
    lat: float
    lon: float
    confidence: float
    radius_m: float
    method: str
    place_id: int | None
    label: str | None
    candidates: int


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6_371_000.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def confidence(prior: float, dispersion_m: float) -> float:
    return prior * math.exp(-dispersion_m / SIGMA_M)


CLUSTER_M = 300.0  # кандидаты ближе этого считаются согласными


def combine(cands: list[Candidate]) -> GeoResult | None:
    """Объединяет кандидатов каскада в одну точку с оценкой уверенности.

    Кандидаты группируются в кластеры согласных (ближе CLUSTER_M к лучшему
    кандидату кластера). Выбирается кластер с наибольшим суммарным весом
    (априорная точность × сходство строки). Точка — лучший кандидат кластера,
    радиус — базовый радиус шага плюс разброс внутри кластера.
    Несогласные кандидаты не раздувают радиус, а снижают уверенность:

        conf = w_best · share · exp(−spread / σ) + 0.05 · (согласных − 1),

    где share — доля веса выбранного кластера в общем весе кандидатов.
    Так площадка-сеть с филиалом в другом районе не растягивает круг на весь город.
    """
    cands = [c for c in cands if ALMATY.contains(c.lat, c.lon)]
    if not cands:
        return None
    clusters: list[list[Candidate]] = []
    for c in sorted(cands, key=lambda c: c.prior, reverse=True):
        for cl in clusters:
            if haversine_m(cl[0].lat, cl[0].lon, c.lat, c.lon) < CLUSTER_M:
                cl.append(c)
                break
        else:
            clusters.append([c])
    total = sum(c.prior for c in cands)
    cluster = max(clusters, key=lambda cl: sum(c.prior for c in cl))
    best = cluster[0]
    share = sum(c.prior for c in cluster) / total if total else 1.0
    others = cluster[1:]
    if others:
        wsum = sum(c.prior for c in others)
        spread = sum(haversine_m(best.lat, best.lon, c.lat, c.lon) * c.prior for c in others) / wsum
    else:
        spread = 0.0
    conf = confidence(best.prior * share, spread)
    conf = min(1.0, conf + 0.05 * len(others))
    radius = METHODS[best.method][1] + spread
    return GeoResult(best.lat, best.lon, round(conf, 3), round(radius, 1), best.method,
                     best.place_id, best.label, len(cands))


# ---------- газетир ----------

def gazetteer(conn: psycopg.Connection, name: str, min_sim: float = 0.35) -> Candidate | None:
    q = name.strip().lower()
    if len(q) < 3:
        return None
    row = conn.execute(
        """
        SELECT id, name, ST_Y(geom) AS lat, ST_X(geom) AS lon,
               greatest(similarity(search_text, %(q)s), word_similarity(%(q)s, search_text),
                        CASE WHEN %(q)s = ANY(SELECT lower(a) FROM unnest(aliases) a) OR lower(name) = %(q)s
                             THEN 1.0 ELSE 0 END) AS sim
        FROM places
        WHERE search_text %% %(q)s OR %(q)s <%% search_text OR lower(name) = %(q)s
        ORDER BY sim DESC LIMIT 1
        """,
        {"q": q},
    ).fetchone()
    if not row or row["sim"] < min_sim:
        return None
    return Candidate(row["lat"], row["lon"], "gazetteer_venue", float(row["sim"]), row["id"], row["name"])


# ---------- Nominatim ----------

class _RateLimiter:
    """Не чаще 1 запроса в секунду — требование политики публичного Nominatim."""

    def __init__(self, interval: float = 1.1):
        self.interval, self.last, self.lock = interval, 0.0, threading.Lock()

    def wait(self) -> None:
        with self.lock:
            delay = self.last + self.interval - time.monotonic()
            if delay > 0:
                time.sleep(delay)
            self.last = time.monotonic()


_limiter = _RateLimiter()
_http = httpx.Client(timeout=20, headers={"User-Agent": settings.nominatim_user_agent})


@lru_cache(maxsize=4096)
def _nominatim(query: str, with_geometry: bool = False) -> tuple:
    _limiter.wait()
    params = {
        "q": query,
        "format": "jsonv2",
        "limit": 3,
        "countrycodes": "kz",
        "accept-language": "ru",
        "viewbox": f"{ALMATY.min_lon},{ALMATY.max_lat},{ALMATY.max_lon},{ALMATY.min_lat}",
        "bounded": 1,
    }
    if with_geometry:
        params["polygon_geojson"] = 1
    try:
        r = _http.get(f"{settings.nominatim_url}/search", params=params)
        r.raise_for_status()
        return tuple(r.json())
    except (httpx.HTTPError, ValueError) as e:
        log.warning("nominatim failed for %r: %s", query, e)
        return ()


def _token_overlap(a: str, b: str) -> float:
    ta = {t for t in a.lower().replace(",", " ").split() if len(t) > 2}
    tb = {t for t in b.lower().replace(",", " ").split() if len(t) > 2}
    return len(ta & tb) / len(ta) if ta else 0.0


def nominatim(query: str, method: str) -> Candidate | None:
    res = _nominatim(f"{query}, Алматы")
    if not res:
        return None
    top = res[0]
    s = max(0.5, _token_overlap(query, top.get("display_name", "")))
    return Candidate(float(top["lat"]), float(top["lon"]), method, s, None, top.get("display_name"))


# ---------- Photon ----------

_photon_limiter = _RateLimiter(1.0)


@lru_cache(maxsize=4096)
def _photon(query: str) -> tuple:
    _photon_limiter.wait()
    params = {
        "q": query,
        "limit": 3,
        "bbox": f"{ALMATY.min_lon},{ALMATY.min_lat},{ALMATY.max_lon},{ALMATY.max_lat}",
    }
    try:
        r = _http.get(f"{settings.photon_url}/api/", params=params)
        r.raise_for_status()
        return tuple(r.json().get("features", []))
    except (httpx.HTTPError, ValueError) as e:
        log.warning("photon failed for %r: %s", query, e)
        return ()


_WORD = re.compile(r"\w+", re.U)
_CITY = {"алматы", "almaty", "алма-ата"}


def _words(text: str) -> list[str]:
    text = text.lower().replace("'", "").replace("’", "").translate(streets._FOLD)
    return _WORD.findall(text)


def _all_words_match(query: str, label: str) -> bool:
    """Каждое слово запроса есть в ответе (с точностью до окончания: «Жамбыла» ≈ «Жамбыл»)."""
    have = _words(label)
    return all(any(h == w or (len(w) > 3 and h[:4] == w[:4]) for h in have) for w in _words(query))


def photon(query: str, method: str) -> Candidate | None:
    """Площадка — все слова названия совпали; адрес — совпали улица, её тип и номер дома."""
    want_kind = streets.kind(query)
    if method == "photon_address":  # Photon точнее находит дом без «көшесі/даңғылы»
        query = re.sub(r"\s*(көшесі|даңғылы|улица|проспект)\s*", " ", query).strip()
    number = next((w for w in _words(query) if w[0].isdigit()), None)
    for f in _photon(query):
        props, (lon, lat) = f.get("properties", {}), f["geometry"]["coordinates"]
        city = str(props.get("city") or props.get("county") or "").lower()
        if city and not any(c in city for c in _CITY):
            continue  # посёлок в пределах bbox, но не город
        name, street, house = props.get("name") or "", props.get("street") or "", str(props.get("housenumber") or "")
        if method == "photon_venue":
            if not name or not _all_words_match(query, name):
                continue
        else:
            if number and house.lower().replace(" ", "") != number:
                continue
            words = " ".join(w for w in _words(query) if not w[0].isdigit())
            if not street or not _all_words_match(words, street):
                continue
            got_kind = streets.kind(street)
            # проспекты в OSM всегда подписаны «даңғылы/проспект», поэтому для них тип обязателен
            if want_kind and got_kind != want_kind and (got_kind or want_kind == "avenue"):
                continue  # «Достық даңғылы 85» ≠ «улица Достык, 85» в посёлке
        label = ", ".join(x for x in (name, street, house) if x)
        return Candidate(lat, lon, method, 1.0, None, label)
    return None


_STREET_PREFIX = re.compile(r"^(ул\.?|улица|пр\.?|просп\.?|проспект|мкр\.?|микрорайон|пер\.?|б-р|бульвар)\s+", re.I)


def kazakh_addresses(addr: str) -> list[str]:
    """«пр. Абая, 52» → [«Абай даңғылы 52», …] по словарю улиц из OSM."""
    parts = [p.strip() for p in addr.split(",") if p.strip()]
    house = next((p for p in parts if p[:1].isdigit()), None)
    street = next((p for p in parts if not p[:1].isdigit() and p.lower() not in ("алматы", "almaty")), None)
    if not street:
        return []
    want = streets.kind(street)
    names = [kk for kk in streets.to_kazakh(street)
             if any(ch.isalpha() for ch in kk) and (not want or streets.kind(kk) in ("", want))]
    return [f"{kk} {house}" if house else kk for kk in names]


def normalize_address(addr: str) -> str:
    """«ул. Жамбыла, 133» → «Жамбыла 133»: геокодеры OSM лучше понимают без сокращений."""
    parts = [p.strip() for p in addr.split(",") if p.strip() and p.strip().lower() not in ("алматы", "almaty")]
    parts = [_STREET_PREFIX.sub("", p) for p in parts]
    return " ".join(parts)


def intersection(street_a: str, street_b: str) -> Candidate | None:
    """Точка пересечения двух улиц по их геометриям из OSM."""
    from shapely.geometry import shape
    from shapely.ops import nearest_points

    geoms = []
    for street in (street_a, street_b):
        res = _nominatim(f"улица {street}, Алматы", with_geometry=True)
        lines = [shape(r["geojson"]) for r in res if r.get("geojson", {}).get("type") in ("LineString", "MultiLineString")]
        if not lines:
            return None
        geoms.append(lines)
    best = None
    for ga in geoms[0]:
        for gb in geoms[1]:
            pa, pb = nearest_points(ga, gb)
            d = haversine_m(pa.y, pa.x, pb.y, pb.x)
            if best is None or d < best[0]:
                best = (d, (pa.y + pb.y) / 2, (pa.x + pb.x) / 2)
    if best is None or best[0] > 80:  # улицы не пересекаются
        return None
    return Candidate(best[1], best[2], "intersection", 1.0 - best[0] / 160, None, f"{street_a} / {street_b}")


# ---------- каскад ----------

def resolve(conn: psycopg.Connection, ev: ExtractedEvent, use_network: bool = True) -> GeoResult | None:
    cands: list[Candidate] = []

    if ev.venue_name:
        if c := gazetteer(conn, ev.venue_name):
            cands.append(c)
        elif use_network and ((c := photon(ev.venue_name, "photon_venue"))
                              or (c := nominatim(ev.venue_name, "nominatim_venue"))):
            cands.append(c)

    if ev.street_address and use_network:
        addr = normalize_address(ev.street_address)
        c = next((c for kk in kazakh_addresses(ev.street_address) if (c := photon(kk, "photon_address"))), None)
        if c := (c or photon(addr, "photon_address") or nominatim(addr, "nominatim_address")):
            cands.append(c)

    if ev.intersection and len(ev.intersection) == 2 and use_network:
        if c := intersection(*ev.intersection):
            cands.append(c)

    for lm in ev.landmarks[:3]:
        if c := gazetteer(conn, lm):
            c.method = "gazetteer_landmark"
            cands.append(c)
        elif use_network and (c := nominatim(lm, "nominatim_landmark")):
            cands.append(c)

    # дословный текст — только если более точных кандидатов нет
    if not cands and ev.place_text:
        if c := gazetteer(conn, ev.place_text, min_sim=0.45):
            c.method = "gazetteer_landmark"
            cands.append(c)
        elif use_network and (c := nominatim(ev.place_text, "nominatim_place_text")):
            cands.append(c)

    return combine(cands)
