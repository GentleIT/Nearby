"""ULID: 48 бит времени в миллисекундах + 80 бит случайности, Crockford Base32.

Продолжение ручной реализации из Nearby (internal/ulid): идентификаторы
сортируются по времени создания, что удобно для публикаций и событий.
"""
from __future__ import annotations

import os
import time

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_ulid(ts_ms: int | None = None) -> str:
    if ts_ms is None:
        ts_ms = int(time.time() * 1000)
    if not 0 <= ts_ms < (1 << 48):
        raise ValueError("timestamp does not fit into 48 bits")
    value = (ts_ms << 80) | int.from_bytes(os.urandom(10), "big")
    out = []
    for _ in range(26):  # 128 бит = 26 символов по 5 бит (старшие 2 бита — нули)
        out.append(_ALPHABET[value & 31])
        value >>= 5
    return "".join(reversed(out))


def ulid_time_ms(ulid: str) -> int:
    value = 0
    for ch in ulid[:10]:
        value = (value << 5) | _ALPHABET.index(ch)
    return value
