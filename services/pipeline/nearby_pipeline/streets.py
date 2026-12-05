"""Словарь улиц Алматы «русское название → казахское» из OpenStreetMap.

Афиши пишут адреса по-русски («ул. Жамбыла, 133»), а в OSM улицы Алматы чаще
названы по-казахски («Жамбыл көшесі»), поэтому геокодер не находит дом.
Словарь строится один раз командой `seed-streets` из тегов name и name:ru
и хранится в репозитории (db/seed/streets_almaty.json).
"""
from __future__ import annotations

import json
import logging
import re
import time
from functools import lru_cache
from pathlib import Path

import httpx

from .config import settings
from .quadtree import ALMATY

log = logging.getLogger(__name__)

PATH = Path(__file__).resolve().parents[3] / "db" / "seed" / "streets_almaty.json"
OVERPASS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)

_TYPE_WORDS = re.compile(
    r"\b(улица|ул|проспект|просп|пр|переулок|пер|бульвар|б-р|микрорайон|мкр|шоссе|тракт|площадь|пл|"
    r"көшесі|даңғылы|тұйық|шағын ауданы|ш\.а|алаңы|жолы)\b\.?", re.I)
# Казахские буквы → ближайшие русские, чтобы сравнивать написания
_FOLD = str.maketrans("әғқңөұүһі", "агкноуухи")


_KIND = (
    ("avenue", re.compile(r"(?<!\w)(проспект|просп|пр|даңғылы)(?!\w)", re.I)),
    ("street", re.compile(r"(?<!\w)(улица|ул|көшесі)(?!\w)", re.I)),
    ("district", re.compile(r"(?<!\w)(микрорайон|мкр|шағын ауданы)(?!\w)", re.I)),
)
# Чем крупнее дорога, тем вероятнее, что афиша имеет в виду её
_RANK = {"trunk": 0, "primary": 1, "secondary": 2, "tertiary": 3, "unclassified": 4, "residential": 5,
         "living_street": 6, "service": 7, "pedestrian": 7}


def key(name: str) -> str:
    """«ул. Жамбыла» и «улица Жамбыла» → «жамбыла»."""
    k = _TYPE_WORDS.sub(" ", name.lower().replace("ё", "е"))
    return " ".join(k.translate(_FOLD).replace("-", " ").split())


def kind(name: str) -> str:
    return next((k for k, rx in _KIND if rx.search(name)), "")


def _stem(k: str) -> str:
    """Родительный падеж русских названий: «жамбыла» → «жамбыл», «тулебаева» → «тулебаев»."""
    return " ".join(w[:-1] if len(w) > 4 and w[-1] in "аяы" else w for w in k.split())


def _keys(name: str, kd: str) -> list[tuple[int, str]]:
    """Ключи поиска по убыванию точности: с типом улицы, без типа, по последнему слову
    («Мукана Тулебаева» → «тулебаев»)."""
    full = _stem(key(name))
    if not full:
        return []
    out = [(0, f"{kd}:{full}"), (1, f":{full}")]
    out.append((2, f"~:{full.split()[-1]}"))
    return out


def build(elements: list[dict], per_key: int = 3) -> dict[str, list[str]]:
    """Ключ → до трёх казахских названий, лучшие первыми: точность ключа,
    казахское написание, класс дороги. Старые названия (old_name) — ниже текущих."""
    best: dict[str, dict[str, tuple]] = {}
    for e in elements:
        t = e.get("tags", {})
        kk = t.get("name") or t.get("name:kk")
        if not kk:
            continue
        rank = _RANK.get(t.get("highway", ""), 8)
        # казахское написание (его и ищет геокодер) предпочтительнее русского в теге name
        not_kazakh = not re.search(r"[әғқңөұүһі]|көшесі|даңғылы", kk.lower())
        kd = kind(t.get("name:ru") or "") or kind(kk)
        variants = ((t.get("name:ru"), 0), (kk, 0), (t.get("old_name:ru"), 3), (t.get("old_name"), 3))
        for variant, penalty in variants:
            if not variant:
                continue
            for prio, k in _keys(variant, kd):
                cand = (prio + penalty, not_kazakh, rank)
                slot = best.setdefault(k, {})
                if kk not in slot or cand < slot[kk]:
                    slot[kk] = cand
    return {k: [name for name, _ in sorted(v.items(), key=lambda x: x[1])[:per_key]]
            for k, v in sorted(best.items())}


def download() -> dict[str, str]:
    q = (f'[out:json][timeout:150];way["highway"]["name"]'
         f'({ALMATY.min_lat},{ALMATY.min_lon},{ALMATY.max_lat},{ALMATY.max_lon});out tags;')
    headers = {"User-Agent": settings.nominatim_user_agent}
    for attempt in range(6):
        for url in OVERPASS:
            try:
                r = httpx.post(url, data={"data": q}, headers=headers, timeout=200)
                r.raise_for_status()
                return build(r.json()["elements"])
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.warning("overpass %s: %s", url, e)
        time.sleep(30 * (attempt + 1))
    raise RuntimeError("Overpass недоступен, попробуйте позже")


def save(mapping: dict[str, str]) -> None:
    PATH.write_text(json.dumps(mapping, ensure_ascii=False, indent=0), encoding="utf-8")


@lru_cache(maxsize=1)
def mapping() -> dict[str, str]:
    try:
        return json.loads(PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        log.warning("нет %s: выполните seed-streets", PATH.name)
        return {}


def to_kazakh(street: str) -> list[str]:
    """Казахские названия улицы по русскому написанию из афиши, вероятные первыми."""
    m, out = mapping(), []
    for _, k in _keys(street, kind(street)):
        for v in m.get(k, []):
            if v not in out:
                out.append(v)
    return out[:4]
