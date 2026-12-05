"""Оценка достоверности события по совокупности независимых источников.

cred(E) = 1 − Π_{s ∈ S(E)} (1 − r_s · q_s)

S(E) — независимые источники (пересылки одного поста — один источник),
r_s — репутация источника, q_s — полнота извлечения из его публикации.
Подтверждение с сайта-афиши даёт r ≈ 1.
"""
from __future__ import annotations

from dataclasses import dataclass

SITE_REPUTATION = 0.98


@dataclass
class Evidence:
    origin: str          # независимый источник: forwarded_from или platform:handle
    reputation: float    # r_s
    completeness: float  # q_s


def credibility(evidence: list[Evidence]) -> float:
    # Внутри одного независимого источника берём лучшую публикацию.
    best: dict[str, float] = {}
    for e in evidence:
        v = max(0.0, min(1.0, e.reputation)) * max(0.0, min(1.0, e.completeness))
        best[e.origin] = max(best.get(e.origin, 0.0), v)
    p_all_wrong = 1.0
    for v in best.values():
        p_all_wrong *= 1.0 - v
    return round(1.0 - p_all_wrong, 4)


def origin_of(platform: str, handle: str, forwarded_from: str | None) -> str:
    return f"fwd:{forwarded_from.lower()}" if forwarded_from else f"{platform}:{handle.lower()}"


def updated_reputation(confirmed: int, total: int, prior: float = 0.5, prior_weight: float = 4.0) -> float:
    """Репутация как сглаженная доля подтверждённых событий источника
    (бета-биномиальное сглаживание, чтобы новые каналы не получали 0 или 1)."""
    return round((confirmed + prior * prior_weight) / (total + prior_weight), 4)
