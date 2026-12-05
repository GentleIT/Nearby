"""Модели данных конвейера."""
from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, Field


class RawPost(BaseModel):
    """Публикация из любого источника в нормализованном виде."""
    platform: str                      # telegram | threads | instagram | site | manual
    source_handle: str                 # канал, аккаунт или домен
    source_title: str | None = None
    external_id: str
    url: str | None = None
    published_at: datetime
    text: str = ""
    media_urls: list[str] = Field(default_factory=list)
    image_b64: list[str] = Field(default_factory=list, description="JPEG/PNG в base64 для анализа афиш")
    views: int | None = None
    forwards: int | None = None
    forwarded_from: str | None = None
    # для сайтов-афиш: уже структурированные поля из schema.org Event
    structured: dict | None = None


class Category(str, Enum):
    concert = "concert"
    exhibition = "exhibition"
    lecture = "lecture"
    market = "market"
    sport = "sport"
    party = "party"
    theatre = "theatre"
    cinema = "cinema"
    kids = "kids"
    festival = "festival"
    standup = "standup"
    workshop = "workshop"
    other = "other"


class ExtractedEvent(BaseModel):
    """Схема структурированного вывода LLM. Поля без данных — null."""
    is_event: bool = Field(description="True, если публикация анонсирует конкретное событие с местом и временем в Алматы")
    title: str | None = Field(None, description="Короткое название события, без эмодзи")
    category: Category | None = None
    description: str | None = Field(None, description="1–2 предложения: что будет")
    place_text: str | None = Field(None, description="Место дословно, как в тексте или на афише")
    venue_name: str | None = Field(None, description="Название площадки, если есть (клуб, театр, ТРЦ, парк)")
    street_address: str | None = Field(None, description="Улица и дом, если указаны, например 'Абая 150'")
    intersection: list[str] | None = Field(None, description="Две улицы, если место задано перекрёстком")
    landmarks: list[str] = Field(default_factory=list, description="Ориентиры: 'ЦУМ', 'фонтан на Арбате'")
    starts_at: datetime | None = Field(None, description="Начало в ISO 8601 с часовым поясом +05:00")
    ends_at: datetime | None = None
    price_min: float | None = Field(None, description="Минимальная цена в тенге")
    price_max: float | None = None
    is_free: bool | None = None
    ticket_url: str | None = None
    language: str | None = Field(None, description="ru, kk, en или mixed")
    is_cancelled: bool = Field(False, description="True, если пост сообщает об отмене или переносе")
