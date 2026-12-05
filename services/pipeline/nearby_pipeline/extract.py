"""LLM-извлечение структурированного события из публикации (Claude API).

Модель получает текст поста, дату публикации и изображения (афиши) и
возвращает объект ExtractedEvent по JSON-схеме (structured outputs).
Относительные даты («в эту субботу») разрешаются относительно даты
публикации в часовом поясе Asia/Almaty.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import anthropic

from .config import settings
from .models import ExtractedEvent, RawPost

log = logging.getLogger(__name__)

TZ = ZoneInfo(settings.timezone)

# Стабильный системный промпт: не содержит изменяемых данных, поэтому кэшируется.
SYSTEM_PROMPT = """Ты извлекаешь сведения о городских событиях Алматы из публикаций в Telegram, Instagram, Threads и на сайтах-афишах.

Событие — это конкретное мероприятие с местом и временем, куда можно прийти: концерт, выставка, лекция, маркет, вечеринка, спектакль, стендап, кинопоказ, спортивное событие, фестиваль, мастер-класс, детское мероприятие.
Не события: реклама товаров и скидок, новости, вакансии, общие подборки без конкретного мероприятия, посты без времени проведения.

Правила:
- Тексты бывают на русском, казахском, английском и вперемешку. Ответ пиши по-русски.
- Даты указывай в ISO 8601 с поясом +05:00. Относительные даты («завтра», «в эту субботу», «на выходных») считай от даты публикации, которая дана в сообщении. Если год не указан, выбирай ближайшую будущую дату относительно публикации.
- Если указано только время начала, ends_at оставь пустым. Если указана только дата без времени, ставь 00:00 и не выдумывай время.
- Место переписывай в place_text дословно. Отдельно выдели название площадки, адрес, перекрёсток (две улицы) и ориентиры: они нужны для геокодирования.
- Цены — в тенге, числом. «Вход свободный» означает is_free = true.
- Если на изображении (афише) есть дата, место или цена, которых нет в тексте, используй их.
- Если публикация сообщает об отмене или переносе события, ставь is_cancelled = true.
- Ничего не придумывай: неизвестные поля оставляй null."""


def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic(max_retries=3)


def _user_content(post: RawPost) -> list[dict]:
    published_local = post.published_at.astimezone(TZ)
    header = (
        f"Дата публикации: {published_local.isoformat()} ({published_local.strftime('%A')})\n"
        f"Источник: {post.platform} / {post.source_handle}\n"
    )
    if post.forwarded_from:
        header += f"Переслано из: {post.forwarded_from}\n"
    content: list[dict] = []
    for img in post.image_b64[:3]:
        content.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": img}})
    if not post.image_b64:
        for url in post.media_urls[:2]:  # Instagram / Threads отдают ссылки на изображения
            if url.lower().split("?")[0].endswith((".jpg", ".jpeg", ".png", ".webp")) or "cdninstagram" in url:
                content.append({"type": "image", "source": {"type": "url", "url": url}})
    content.append({"type": "text", "text": header + "\nТекст публикации:\n" + (post.text or "(текста нет, только изображение)")})
    return content


def extract(post: RawPost, client: anthropic.Anthropic | None = None) -> ExtractedEvent | None:
    """Возвращает извлечённое событие или None при отказе модели."""
    client = client or _client()
    response = client.beta.messages.parse(
        model=settings.llm_model,
        max_tokens=4096,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": settings.llm_effort},
        system=[{"type": "text", "text": SYSTEM_PROMPT, "cache_control": {"type": "ephemeral"}}],
        messages=[{"role": "user", "content": _user_content(post)}],
        output_format=ExtractedEvent,
    )
    if response.stop_reason == "refusal":
        log.warning("model refused post %s/%s", post.source_handle, post.external_id)
        return None
    ev = response.parsed_output
    if ev is None:
        return None
    return normalize(ev, post.published_at)


def normalize(ev: ExtractedEvent, published_at: datetime) -> ExtractedEvent:
    """Проверки здравого смысла поверх ответа модели."""
    if ev.starts_at is not None:
        if ev.starts_at.tzinfo is None:
            ev.starts_at = ev.starts_at.replace(tzinfo=TZ)
        # «12 января» в декабрьском посте — это следующий год
        if ev.starts_at < published_at - timedelta(days=2):
            try:
                bumped = ev.starts_at.replace(year=ev.starts_at.year + 1)
            except ValueError:  # 29 февраля
                bumped = ev.starts_at + timedelta(days=365)
            if bumped - published_at < timedelta(days=200):
                ev.starts_at = bumped
    if ev.ends_at is not None:
        if ev.ends_at.tzinfo is None:
            ev.ends_at = ev.ends_at.replace(tzinfo=TZ)
        if ev.starts_at and ev.ends_at < ev.starts_at:
            ev.ends_at = None
    if ev.price_min is not None and ev.price_min == 0 and ev.is_free is None:
        ev.is_free = True
    if ev.is_event and ev.starts_at is None:
        # без времени событие нельзя показать на шкале времени
        ev.is_event = False
    return ev


def completeness(ev: ExtractedEvent) -> float:
    """q_s в модели достоверности: доля заполненных ключевых полей."""
    fields = [
        ev.title,
        ev.starts_at,
        ev.place_text or ev.venue_name or ev.street_address,
        ev.category,
        ev.price_min is not None or ev.is_free is not None,
        ev.ticket_url or ev.description,
    ]
    return sum(1 for f in fields if f) / len(fields)


JUDGE_PROMPT = """Ниже два описания событий в Алматы. Это одно и то же мероприятие (одно место, одно время, одна программа), возможно описанное разными словами? Ответь одним словом: да или нет."""


def same_event(a: str, b: str, client: anthropic.Anthropic | None = None) -> bool:
    """LLM-арбитр для пограничных пар при дедупликации."""
    content = f"Событие A:\n{a}\n\nСобытие B:\n{b}"
    try:
        client = client or _client()
        response = client.beta.messages.create(
            model=settings.llm_model,
            max_tokens=1024,
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            output_config={"effort": "low"},
            system=JUDGE_PROMPT,
            messages=[{"role": "user", "content": content}],
        )
    except (TypeError, anthropic.AuthenticationError) as e:
        # нет ключа Claude API: пограничную пару считаем разными событиями
        log.warning("LLM judge unavailable (%s): treating pair as different", type(e).__name__)
        return False
    if response.stop_reason == "refusal":
        return False
    text = "".join(blk.text for blk in response.content if blk.type == "text").strip().lower()
    return text.startswith("да")
