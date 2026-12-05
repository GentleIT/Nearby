"""Комбинированная мера сходства двух событий для дедупликации.

sim(a, b) = α·cos(e_a, e_b) + β·exp(−dist/δ) + γ·exp(−|t_a − t_b|/τ)
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime

ALPHA, BETA, GAMMA = 0.5, 0.25, 0.25
DELTA_M = 300.0            # масштаб расстояния
TAU_H = 2.0                # масштаб разницы во времени, часы
MERGE_THRESHOLD = 0.80     # выше — одно событие
GRAY_LOW = 0.65            # [GRAY_LOW, MERGE_THRESHOLD) — спрашиваем LLM-арбитра
TIME_WINDOW_H = 3.0        # кандидаты ищутся в окне ±3 часа


@dataclass
class Scored:
    total: float
    text: float
    space: float
    time: float


def score(cos_sim: float, dist_m: float, a_start: datetime, b_start: datetime) -> Scored:
    dt_h = abs((a_start - b_start).total_seconds()) / 3600
    s_space = math.exp(-dist_m / DELTA_M)
    s_time = math.exp(-dt_h / TAU_H)
    total = ALPHA * cos_sim + BETA * s_space + GAMMA * s_time
    return Scored(round(total, 4), round(cos_sim, 4), round(s_space, 4), round(s_time, 4))


def decision(total: float) -> str:
    if total >= MERGE_THRESHOLD:
        return "merge"
    if total >= GRAY_LOW:
        return "judge"
    return "new"


class UnionFind:
    """Система непересекающихся множеств для пакетной кластеризации (оценка, пересборка)."""

    def __init__(self, n: int):
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra

    def groups(self) -> list[list[int]]:
        out: dict[int, list[int]] = {}
        for i in range(len(self.parent)):
            out.setdefault(self.find(i), []).append(i)
        return list(out.values())
