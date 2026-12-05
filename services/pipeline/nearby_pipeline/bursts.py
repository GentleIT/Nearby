"""Обнаружение аномальных всплесков упоминаний в ячейках квадродерева.

Для ячейки и часа ожидаемое число упоминаний λ оценивается по истории той
же ячейки в тот же час недели (последние 4 недели) со сглаживанием по
городскому фону. Всплеск: z = (n − λ) / √λ > 3 при n ≥ 3.
"""
from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone

import psycopg

from . import quadtree

log = logging.getLogger(__name__)

Z_THRESHOLD = 3.0
MIN_MENTIONS = 3
WEEKS = 4
LAMBDA_FLOOR = 0.2  # минимум ожидания: в пустой ячейке единичные посты не считаются всплеском


def z_score(n: int, lam: float) -> float:
    lam = max(lam, LAMBDA_FLOOR)
    return (n - lam) / math.sqrt(lam)


def expected(history: list[int], city_share: float) -> float:
    """Среднее по тем же часам прошлых недель, смешанное с долей ячейки
    в городском потоке (эмпирический Байес: мало истории — больше веса фону)."""
    if not history:
        return city_share
    k = len(history)
    w = k / (k + 2)
    return w * (sum(history) / k) + (1 - w) * city_share


def detect(conn: psycopg.Connection, hour: datetime | None = None) -> list[dict]:
    if hour is None:
        hour = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)
    rows = conn.execute("SELECT cell_hash, mentions FROM cell_activity WHERE hour = %s", (hour,)).fetchall()
    if not rows:
        return []
    total_now = sum(r["mentions"] for r in rows)
    n_cells = conn.execute(
        "SELECT count(DISTINCT cell_hash) AS n FROM cell_activity WHERE hour >= %s", (hour - timedelta(weeks=WEEKS),)
    ).fetchone()["n"] or 1
    found = []
    for r in rows:
        past_hours = [hour - timedelta(weeks=i) for i in range(1, WEEKS + 1)]
        hist = conn.execute(
            "SELECT hour, mentions FROM cell_activity WHERE cell_hash = %s AND hour = ANY(%s)",
            (r["cell_hash"], past_hours),
        ).fetchall()
        by_hour = {h["hour"]: h["mentions"] for h in hist}
        history = [by_hour.get(h, 0) for h in past_hours]
        lam = expected(history, total_now / n_cells)
        z = z_score(r["mentions"], lam)
        conn.execute("UPDATE cell_activity SET expected = %s, z_score = %s WHERE cell_hash = %s AND hour = %s",
                     (lam, z, r["cell_hash"], hour))
        if r["mentions"] >= MIN_MENTIONS and z > Z_THRESHOLD:
            lat, lon = quadtree.center(r["cell_hash"])
            summary = _summary(conn, r["cell_hash"], hour)
            conn.execute(
                """
                INSERT INTO bursts (cell_hash, hour, mentions, expected, z_score, center, summary)
                VALUES (%s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s)
                ON CONFLICT (cell_hash, hour) DO UPDATE SET mentions = EXCLUDED.mentions, z_score = EXCLUDED.z_score
                """,
                (r["cell_hash"], hour, r["mentions"], lam, z, lon, lat, summary),
            )
            found.append({"cell": r["cell_hash"], "mentions": r["mentions"], "expected": round(lam, 2), "z": round(z, 2)})
    conn.commit()
    return found


def _summary(conn: psycopg.Connection, cell: str, hour: datetime) -> str | None:
    rows = conn.execute(
        """
        SELECT DISTINCT e.title FROM events e
        JOIN event_posts ep ON ep.event_id = e.id
        JOIN raw_posts p ON p.id = ep.post_id
        WHERE left(e.cell_hash, %s) = %s AND p.published_at >= %s AND p.published_at < %s
        LIMIT 3
        """,
        (len(cell), cell, hour, hour + timedelta(hours=1)),
    ).fetchall()
    return "; ".join(r["title"] for r in rows) or None


def update_reputations(conn: psycopg.Connection) -> int:
    """Репутация источника = сглаженная доля его событий, подтверждённых
    другим независимым источником или сайтом-афишей."""
    from .credibility import updated_reputation

    rows = conn.execute(
        """
        SELECT s.id, count(DISTINCT e.id) AS total,
               count(DISTINCT e.id) FILTER (WHERE e.source_count >= 2) AS confirmed
        FROM sources s
        JOIN raw_posts p ON p.source_id = s.id
        JOIN event_posts ep ON ep.post_id = p.id
        JOIN events e ON e.id = ep.event_id
        WHERE s.platform <> 'site'
        GROUP BY s.id
        """
    ).fetchall()
    for r in rows:
        conn.execute("UPDATE sources SET reputation = %s WHERE id = %s",
                     (updated_reputation(r["confirmed"], r["total"]), r["id"]))
    conn.commit()
    return len(rows)
