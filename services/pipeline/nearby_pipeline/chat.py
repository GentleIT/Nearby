"""Диалоговый поиск по карте (RAG).

1. LLM разбирает вопрос в структурированный фильтр: даты, категории,
   бесплатно ли, ориентир и радиус, смысловая часть запроса.
2. Фильтр выполняется SQL-запросом с PostGIS, смысловая часть —
   векторным поиском pgvector; результаты ранжируются.
3. LLM отвечает по найденным событиям со ссылками на их id,
   а клиент подсвечивает эти события на карте.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import anthropic
from pydantic import BaseModel, Field

from . import embed, geocode
from .config import settings
from .db import connect
from .models import Category

TZ = ZoneInfo(settings.timezone)


class Query(BaseModel):
    date_from: datetime | None = Field(None, description="Начало интервала, ISO 8601 +05:00")
    date_to: datetime | None = Field(None, description="Конец интервала, ISO 8601 +05:00")
    categories: list[Category] = Field(default_factory=list)
    free_only: bool = False
    near_place: str | None = Field(None, description="Ориентир, рядом с которым искать, например 'Ботанический сад'")
    radius_m: int | None = Field(None, description="Радиус поиска в метрах, по умолчанию 2000")
    semantic: str | None = Field(None, description="Смысловая часть запроса для поиска по описанию, например 'джаз', 'для детей'")


class Answer(BaseModel):
    text: str
    event_ids: list[str]
    query: Query


PARSE_PROMPT = """Разбери вопрос пользователя о событиях в Алматы в фильтр поиска.
Даты считай относительно текущего момента, который дан в сообщении. «Выходные» — ближайшие суббота и воскресенье.
Если вопрос не задаёт интервал, оставь даты пустыми."""

ANSWER_PROMPT = """Ты помощник городской карты событий Алматы. Отвечай по-русски, кратко и только по найденным событиям из списка.
Для каждого упомянутого события укажи название, когда и где, и в конце строки его id в квадратных скобках, например [01J...].
Если подходящих событий нет, так и скажи и предложи расширить поиск."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(max_retries=3)


def parse_question(question: str, client: anthropic.Anthropic) -> Query:
    now = datetime.now(TZ)
    resp = client.beta.messages.parse(
        model=settings.llm_model,
        max_tokens=2048,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=PARSE_PROMPT,
        messages=[{"role": "user", "content": f"Сейчас: {now.isoformat()} ({now.strftime('%A')})\nВопрос: {question}"}],
        output_format=Query,
    )
    return resp.parsed_output or Query(semantic=question)


def search(q: Query, limit: int = 12) -> list[dict]:
    now = datetime.now(TZ)
    t0 = q.date_from or now - timedelta(hours=3)
    t1 = q.date_to or now + timedelta(days=14)
    conds = ["e.status = 'active'", "coalesce(e.ends_at, e.starts_at + interval '3 hours') >= %(t0)s",
             "e.starts_at <= %(t1)s"]
    params: dict = {"t0": t0, "t1": t1, "limit": limit}
    if q.categories:
        conds.append("e.category = ANY(%(cats)s)")
        params["cats"] = [c.value for c in q.categories]
    if q.free_only:
        conds.append("e.is_free IS TRUE")
    with connect() as conn:
        if q.near_place:
            cand = geocode.gazetteer(conn, q.near_place) or geocode.nominatim(q.near_place, "nominatim_landmark")
            if cand:
                conds.append("ST_DWithin(e.geom::geography, ST_SetSRID(ST_MakePoint(%(lon)s, %(lat)s), 4326)::geography, %(r)s)")
                params.update(lat=cand.lat, lon=cand.lon, r=q.radius_m or 2000)
        order = "e.credibility DESC, e.starts_at"
        if q.semantic:
            params["vec"] = embed.embed_one(q.semantic)
            order = "(e.embedding <=> %(vec)s) - 0.15 * e.credibility"
        sql = f"""
            SELECT e.id, e.title, e.category, e.starts_at, e.place_name, e.price_min, e.is_free,
                   e.credibility, left(coalesce(e.description, ''), 200) AS description
            FROM events e WHERE {' AND '.join(conds)}
            ORDER BY {order} LIMIT %(limit)s
        """
        return conn.execute(sql, params).fetchall()


def answer(question: str) -> Answer:
    client = _client()
    q = parse_question(question, client)
    rows = search(q)
    listing = "\n".join(
        f"- id={r['id']}; {r['title']}; {r['category']}; {r['starts_at'].astimezone(TZ):%d.%m %H:%M}; "
        f"{r['place_name'] or 'место уточняется'}; "
        f"{'бесплатно' if r['is_free'] else (str(int(r['price_min'])) + ' тг' if r['price_min'] else 'цена не указана')}; "
        f"достоверность {r['credibility']:.2f}; {r['description']}"
        for r in rows
    ) or "(ничего не найдено)"
    resp = client.beta.messages.create(
        model=settings.llm_model,
        max_tokens=4096,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},
        system=ANSWER_PROMPT,
        messages=[{"role": "user", "content": f"Вопрос: {question}\n\nНайденные события:\n{listing}"}],
    )
    if resp.stop_reason == "refusal":
        text = "Не могу ответить на этот вопрос."
    else:
        text = "".join(b.text for b in resp.content if b.type == "text")
    ids = [r["id"] for r in rows if r["id"] in text]
    return Answer(text=text, event_ids=ids, query=q)
