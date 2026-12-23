"""Обработка одной публикации: сохранение → фильтр → извлечение →
геокодирование → эмбеддинг → слияние с существующими событиями →
пересчёт достоверности → уведомление клиентов.
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import timedelta

import numpy as np
import psycopg

from . import credibility as cred
from . import embed, extract, geocode, prefilter, quadtree, similarity, streams
from .db import ensure_source
from .models import Category, ExtractedEvent, RawPost
from .ulid import new_ulid

log = logging.getLogger(__name__)

BLOCK_PRECISION = 6  # ячейки ~620 м: блок 3×3 покрывает ошибку геокодирования


@dataclass
class Outcome:
    post_id: str | None
    status: str           # duplicate | skipped | not_event | no_geo | created | merged | cancelled
    event_id: str | None = None
    detail: str | None = None


# ---------- сохранение публикации ----------

def save_post(conn: psycopg.Connection, post: RawPost) -> tuple[str, bool]:
    """Возвращает (post_id, is_new)."""
    source_id = ensure_source(conn, post.platform, post.source_handle, post.source_title,
                              cred.SITE_REPUTATION if post.platform == "site" else None)
    post_id = new_ulid(int(post.published_at.timestamp() * 1000))
    row = conn.execute(
        """
        INSERT INTO raw_posts (id, source_id, external_id, url, published_at, text, media_urls,
                               views, forwards, forwarded_from)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (source_id, external_id) DO NOTHING
        RETURNING id
        """,
        (post_id, source_id, post.external_id, post.url, post.published_at, post.text,
         post.media_urls, post.views, post.forwards, post.forwarded_from),
    ).fetchone()
    if row is None:
        existing = conn.execute(
            "SELECT id, status FROM raw_posts WHERE source_id = %s AND external_id = %s",
            (source_id, post.external_id),
        ).fetchone()
        # повторно обрабатываем только то, что раньше упало
        return existing["id"], existing["status"] in ("new", "failed")
    return row["id"], True


def set_status(conn: psycopg.Connection, post_id: str, status: str) -> None:
    conn.execute("UPDATE raw_posts SET status = %s WHERE id = %s", (status, post_id))


def save_extraction(conn: psycopg.Connection, post_id: str, ev: ExtractedEvent, model: str) -> float:
    q = extract.completeness(ev)
    place = ev.place_text or ev.venue_name or ev.street_address
    hints = [x for x in [ev.venue_name, ev.street_address, *(ev.intersection or []), *ev.landmarks] if x]
    conn.execute(
        """
        INSERT INTO extractions (post_id, is_event, title, category, description, place_text, place_hints,
                                 starts_at, ends_at, price_min, price_max, is_free, ticket_url, language,
                                 completeness, model, raw_json)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
        ON CONFLICT (post_id) DO UPDATE SET
            is_event = EXCLUDED.is_event, title = EXCLUDED.title, category = EXCLUDED.category,
            description = EXCLUDED.description, place_text = EXCLUDED.place_text,
            place_hints = EXCLUDED.place_hints, starts_at = EXCLUDED.starts_at, ends_at = EXCLUDED.ends_at,
            price_min = EXCLUDED.price_min, price_max = EXCLUDED.price_max, is_free = EXCLUDED.is_free,
            ticket_url = EXCLUDED.ticket_url, language = EXCLUDED.language,
            completeness = EXCLUDED.completeness, model = EXCLUDED.model, raw_json = EXCLUDED.raw_json
        """,
        (post_id, ev.is_event, ev.title, ev.category.value if ev.category else None, ev.description, place,
         hints, ev.starts_at, ev.ends_at, ev.price_min, ev.price_max, ev.is_free, ev.ticket_url,
         ev.language, q, model, json.dumps(ev.model_dump(mode="json"), ensure_ascii=False)),
    )
    return q


# ---------- структурированные данные сайтов-афиш ----------

_STREET_WORD = re.compile(r"(^|\s)(ул\.?|улица|пр\.?|просп|проспект|мкр|микрорайон|пер\.?|б-р|бульвар|көшесі|даңғылы|шоссе|тракт)(\s|$)|\d", re.I)


# Разделы сайтов-афиш и слова в названии → категория (первое совпадение)
CATEGORY_WORDS = (
    (Category.standup, ("stand up", "standup", "стендап", "стэндап", "юмор")),
    (Category.concert, ("концерт", "музык", "concert", "джаз", "рок", "оркестр", "орган")),
    (Category.theatre, ("театр", "спектакл", "опера", "балет", "мюзикл")),
    (Category.exhibition, ("выставк", "музей", "галере", "экспозиц")),
    (Category.cinema, ("кино", "фильм", "показ")),
    (Category.kids, ("детям", "детск", "дети", "для детей")),
    (Category.party, ("вечеринк", "клуб", "party", "dj ")),
    (Category.festival, ("фестивал", "fest")),
    (Category.market, ("маркет", "ярмарк", "market", "барахолк")),
    (Category.lecture, ("лекци", "образован", "конференц", "митап", "meetup", "talk")),
    (Category.workshop, ("мастер-класс", "мастер класс", "воркшоп", "workshop", "курс")),
    (Category.sport, ("спорт", "забег", "йога", "фитнес", "турнир", "матч")),
)


def guess_category(*texts: str | None) -> Category:
    for text in texts:
        t = (text or "").lower()
        for cat, words in CATEGORY_WORDS:
            if any(w in t for w in words):
                return cat
    return Category.other


def split_venue(address: str) -> tuple[str | None, str]:
    """«Harats pub, пр. Аль-Фараби, 7к5а» → («Harats pub», «пр. Аль-Фараби, 7к5а»)."""
    head, _, rest = address.partition(",")
    rest_is_house = rest.strip()[:1].isdigit() and "," not in rest  # «Жамбыла, 133»: head — это улица
    if rest and not rest_is_house and not _STREET_WORD.search(head):
        return head.strip(), rest.strip()
    return None, address.strip()


def from_structured(post: RawPost) -> ExtractedEvent:
    """schema.org Event с сайта-афиши → ExtractedEvent без вызова LLM."""
    s = post.structured or {}
    loc = s.get("location") or {}
    if isinstance(loc, list):
        loc = loc[0] if loc else {}
    addr = loc.get("address") if isinstance(loc, dict) else None
    if isinstance(addr, dict):
        addr = addr.get("streetAddress")
    venue = loc.get("name") if isinstance(loc, dict) else None
    if venue and venue.strip().lower() == (s.get("name") or "").strip().lower():
        venue = None  # некоторые афиши (sxodim) кладут в location.name название события
    if addr and not venue:
        venue, addr = split_venue(addr)
    elif venue and not addr and "," in venue:
        # sxodim с декабря 2026 пишет «площадка, улица, дом» целиком в location.name
        venue, addr = split_venue(venue.replace("\u200b", ""))
    offers = s.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    price = offers.get("price") or offers.get("lowPrice")
    try:
        price = float(str(price).replace(" ", "")) if price not in (None, "") else None
    except ValueError:
        price = None
    ev = ExtractedEvent(
        is_event=True,
        title=s.get("name"),
        category=guess_category(" ".join(s.get("_breadcrumbs", [])[1:]), s.get("name")),
        description=(s.get("description") or "")[:300] or None,
        place_text=", ".join(x for x in (venue, addr) if x) or None,
        venue_name=venue,
        street_address=addr,
        starts_at=s.get("startDate"),
        ends_at=s.get("endDate"),
        price_min=price,
        is_free=(price == 0) if price is not None else None,
        ticket_url=offers.get("url") or post.url,
    )
    return extract.normalize(ev, post.published_at)


# ---------- слияние ----------

def find_candidates(conn: psycopg.Connection, lat: float, lon: float, starts_at, vec: np.ndarray) -> list[dict]:
    """Кандидаты на слияние: блок 3×3 ячеек квадродерева вокруг точки и окно ±3 ч,
    плюс до 5 ближайших по смыслу событий того же окна по всему городу
    (на случай грубого геокодирования)."""
    window = timedelta(hours=similarity.TIME_WINDOW_H)
    cells = quadtree.block(quadtree.encode(lat, lon, BLOCK_PRECISION))
    rows = conn.execute(
        """
        (SELECT id, title, description, place_name, starts_at, ST_Y(geom) AS lat, ST_X(geom) AS lon,
                embedding, geo_confidence
         FROM events
         WHERE status <> 'hidden' AND left(cell_hash, %(p)s) = ANY(%(cells)s)
           AND starts_at BETWEEN %(t0)s AND %(t1)s)
        UNION
        (SELECT id, title, description, place_name, starts_at, ST_Y(geom) AS lat, ST_X(geom) AS lon,
                embedding, geo_confidence
         FROM events
         WHERE status <> 'hidden' AND starts_at BETWEEN %(t0)s AND %(t1)s
         ORDER BY embedding <=> %(vec)s LIMIT 5)
        """,
        {"p": BLOCK_PRECISION, "cells": cells, "t0": starts_at - window, "t1": starts_at + window, "vec": vec},
    ).fetchall()
    return rows


def best_match(cands: list[dict], ev: ExtractedEvent, lat: float, lon: float, vec: np.ndarray,
               use_judge: bool = True) -> tuple[dict | None, float]:
    best, best_score = None, 0.0
    for c in cands:
        cs = embed.cosine(vec, c["embedding"]) if c["embedding"] is not None else 0.0
        d = geocode.haversine_m(lat, lon, c["lat"], c["lon"])
        sc = similarity.score(cs, d, ev.starts_at, c["starts_at"])
        if sc.total > best_score:
            best, best_score = c, sc.total
    if best is None:
        return None, 0.0
    verdict = similarity.decision(best_score)
    if verdict == "merge":
        return best, best_score
    if verdict == "judge" and use_judge:
        a = f"{ev.title}\n{ev.description or ''}\n{ev.place_text or ''}\n{ev.starts_at}"
        b = f"{best['title']}\n{best['description'] or ''}\n{best['place_name'] or ''}\n{best['starts_at']}"
        if extract.same_event(a, b):
            return best, best_score
    return None, best_score


def recompute_credibility(conn: psycopg.Connection, event_id: str) -> float:
    rows = conn.execute(
        """
        SELECT s.platform, s.handle, s.reputation, p.forwarded_from, coalesce(x.completeness, 0.5) AS q
        FROM event_posts ep
        JOIN raw_posts p ON p.id = ep.post_id
        JOIN sources s ON s.id = p.source_id
        LEFT JOIN extractions x ON x.post_id = p.id
        WHERE ep.event_id = %s
        """,
        (event_id,),
    ).fetchall()
    evidence = [cred.Evidence(cred.origin_of(r["platform"], r["handle"], r["forwarded_from"]),
                              r["reputation"], r["q"]) for r in rows]
    value = cred.credibility(evidence)
    conn.execute(
        "UPDATE events SET credibility = %s, source_count = %s, updated_at = now() WHERE id = %s",
        (value, len({e.origin for e in evidence}), event_id),
    )
    return value


def image_of(post: RawPost) -> str | None:
    """Афиша события: image из schema.org или первая картинка поста (http-ссылка)."""
    img = (post.structured or {}).get("image")
    if isinstance(img, list):
        img = img[0] if img else None
    if isinstance(img, dict):
        img = img.get("url")
    if isinstance(img, str) and img.startswith("http"):
        return img
    return next((u for u in post.media_urls if u.startswith("http")), None)


def create_event(conn: psycopg.Connection, ev: ExtractedEvent, geo: geocode.GeoResult, vec: np.ndarray,
                 image_url: str | None = None) -> str:
    event_id = new_ulid()
    conn.execute(
        """
        INSERT INTO events (id, title, category, description, starts_at, ends_at, place_name, place_id,
                            geom, geo_radius_m, geo_confidence, geo_method, cell_hash,
                            price_min, price_max, is_free, ticket_url, embedding, status, image_url)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s,%s,%s,%s,
                %s,%s,%s,%s,%s,%s,%s)
        """,
        (event_id, ev.title or "Событие", (ev.category or Category.other).value, ev.description,
         ev.starts_at, ev.ends_at, ev.venue_name or ev.place_text or geo.label, geo.place_id,
         geo.lon, geo.lat, geo.radius_m, geo.confidence, geo.method, quadtree.encode(geo.lat, geo.lon),
         ev.price_min, ev.price_max, ev.is_free, ev.ticket_url, vec,
         "cancelled" if ev.is_cancelled else "active", image_url),
    )
    return event_id


def merge_into(conn: psycopg.Connection, event_id: str, ev: ExtractedEvent, geo: geocode.GeoResult,
               trusted: bool, image_url: str | None = None) -> None:
    """Дополняет событие: пустые поля заполняются, а данные сайта-афиши
    (trusted) имеют приоритет для времени, цены и ссылки на билеты.
    Координаты заменяются, если новое геокодирование увереннее."""
    conn.execute(
        """
        UPDATE events SET
          description = coalesce(description, %(description)s),
          ends_at     = CASE WHEN %(trusted)s THEN coalesce(%(ends_at)s, ends_at) ELSE coalesce(ends_at, %(ends_at)s) END,
          starts_at   = CASE WHEN %(trusted)s THEN coalesce(%(starts_at)s, starts_at) ELSE starts_at END,
          price_min   = CASE WHEN %(trusted)s THEN coalesce(%(price_min)s, price_min) ELSE coalesce(price_min, %(price_min)s) END,
          price_max   = coalesce(price_max, %(price_max)s),
          is_free     = coalesce(is_free, %(is_free)s),
          image_url   = coalesce(image_url, %(image_url)s),
          ticket_url  = CASE WHEN %(trusted)s THEN coalesce(%(ticket_url)s, ticket_url) ELSE coalesce(ticket_url, %(ticket_url)s) END,
          category    = CASE WHEN category = 'other' THEN %(category)s ELSE category END,
          status      = CASE WHEN %(cancelled)s THEN 'cancelled' ELSE status END,
          geom        = CASE WHEN %(conf)s > geo_confidence THEN ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326) ELSE geom END,
          cell_hash   = CASE WHEN %(conf)s > geo_confidence THEN %(cell)s ELSE cell_hash END,
          geo_radius_m = CASE WHEN %(conf)s > geo_confidence THEN %(radius)s ELSE geo_radius_m END,
          geo_method  = CASE WHEN %(conf)s > geo_confidence THEN %(method)s ELSE geo_method END,
          geo_confidence = greatest(geo_confidence, %(conf)s),
          updated_at  = now()
        WHERE id = %(id)s
        """,
        {"id": event_id, "description": ev.description, "trusted": trusted, "ends_at": ev.ends_at,
         "starts_at": ev.starts_at, "price_min": ev.price_min, "price_max": ev.price_max,
         "is_free": ev.is_free, "ticket_url": ev.ticket_url, "image_url": image_url,
         "category": (ev.category or Category.other).value, "cancelled": ev.is_cancelled,
         "conf": geo.confidence, "lat": geo.lat, "lon": geo.lon, "cell": quadtree.encode(geo.lat, geo.lon),
         "radius": geo.radius_m, "method": geo.method},
    )


def record_activity(conn: psycopg.Connection, lat: float, lon: float, published_at) -> None:
    """Счётчик упоминаний по ячейкам для обнаружения всплесков."""
    conn.execute(
        """
        INSERT INTO cell_activity (cell_hash, hour, mentions) VALUES (%s, date_trunc('hour', %s::timestamptz), 1)
        ON CONFLICT (cell_hash, hour) DO UPDATE SET mentions = cell_activity.mentions + 1
        """,
        (quadtree.encode(lat, lon, quadtree.BURST_PRECISION), published_at),
    )


def backfill_image(conn: psycopg.Connection, post_id: str, post: RawPost) -> None:
    """Повторно собранный пост может принести афишу, которой у события ещё нет."""
    img = image_of(post)
    if img:
        conn.execute(
            """UPDATE events SET image_url = %s
               WHERE image_url IS NULL AND id IN (SELECT event_id FROM event_posts WHERE post_id = %s)""",
            (img, post_id),
        )


# ---------- главный вход ----------

def process(conn: psycopg.Connection, post: RawPost, use_network: bool = True) -> Outcome:
    post_id, is_new = save_post(conn, post)
    if not is_new:
        backfill_image(conn, post_id, post)
        return Outcome(post_id, "duplicate")

    if post.structured is None and not prefilter.looks_like_event(post.text, bool(post.image_b64 or post.media_urls)):
        set_status(conn, post_id, "skipped")
        return Outcome(post_id, "skipped", detail=f"prefilter score {prefilter.score(post.text):.1f}")

    if post.structured is not None:
        ev, model = from_structured(post), "schema.org"
    else:
        ev = extract.extract(post)
        model = extract.settings.llm_model
        if ev is None:
            set_status(conn, post_id, "failed")
            return Outcome(post_id, "skipped", detail="model refused")
    save_extraction(conn, post_id, ev, model)

    if not ev.is_event:
        set_status(conn, post_id, "skipped")
        return Outcome(post_id, "not_event")

    geo = geocode.resolve(conn, ev, use_network=use_network)
    if geo is None:
        set_status(conn, post_id, "failed")
        return Outcome(post_id, "no_geo", detail=ev.place_text)

    record_activity(conn, geo.lat, geo.lon, post.published_at)
    vec = embed.embed_one(embed.event_text(ev.title, ev.description, ev.place_text or ev.venue_name))
    match, sc = best_match(find_candidates(conn, geo.lat, geo.lon, ev.starts_at, vec), ev, geo.lat, geo.lon,
                           vec, use_judge=use_network)

    if match is not None:
        event_id = match["id"]
        merge_into(conn, event_id, ev, geo, trusted=post.platform == "site", image_url=image_of(post))
        status = "cancelled" if ev.is_cancelled else "merged"
    else:
        event_id = create_event(conn, ev, geo, vec, image_of(post))
        status = "created"

    conn.execute(
        "INSERT INTO event_posts (event_id, post_id, similarity) VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
        (event_id, post_id, sc if match is not None else None),
    )
    recompute_credibility(conn, event_id)
    set_status(conn, post_id, "merged" if match is not None else "extracted")
    conn.commit()
    try:
        streams.notify_event(event_id, status)
    except Exception:  # Redis недоступен — событие всё равно сохранено
        log.warning("could not publish event notification", exc_info=True)
    return Outcome(post_id, status, event_id, f"sim={sc:.2f}")
