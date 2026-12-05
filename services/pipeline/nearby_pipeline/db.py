"""Пул соединений PostgreSQL (psycopg 3) с поддержкой pgvector."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

import psycopg
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from .config import settings

_pool: ConnectionPool | None = None


def _configure(conn: psycopg.Connection) -> None:
    register_vector(conn)


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        _pool = ConnectionPool(
            settings.database_url,
            min_size=1,
            max_size=8,
            kwargs={"row_factory": dict_row},
            configure=_configure,
            open=True,
        )
    return _pool


@contextmanager
def connect() -> Iterator[psycopg.Connection]:
    with pool().connection() as conn:
        yield conn


def ensure_source(conn: psycopg.Connection, platform: str, handle: str, title: str | None = None,
                  reputation: float | None = None) -> int:
    row = conn.execute(
        """
        INSERT INTO sources (platform, handle, title, reputation)
        VALUES (%s, %s, %s, coalesce(%s, 0.5))
        ON CONFLICT (platform, handle) DO UPDATE SET title = coalesce(EXCLUDED.title, sources.title)
        RETURNING id
        """,
        (platform, handle, title, reputation),
    ).fetchone()
    return row["id"]
