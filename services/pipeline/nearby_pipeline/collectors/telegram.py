"""Сборщик публичных Telegram-каналов через официальный MTProto API (Telethon).

Нужны TELEGRAM_API_ID и TELEGRAM_API_HASH (my.telegram.org) и отдельный
аккаунт. При первом запуске Telethon спросит номер телефона и код —
выполните `python -m nearby_pipeline telegram-login`. Сборщик только читает
публичные каналы и соблюдает ограничения частоты (FloodWait).
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import base64
import json
import logging
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.tl.types import MessageMediaPhoto

from ..config import settings
from ..models import RawPost
from .. import streams

log = logging.getLogger(__name__)

STATE_FILE = Path("data/telegram_state.json")  # последний обработанный id по каналу


def _load_state() -> dict[str, int]:
    return json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}


def _save_state(state: dict[str, int]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state))


def client() -> TelegramClient:
    if not settings.telegram_api_id or not settings.telegram_api_hash:
        raise SystemExit("Заполните TELEGRAM_API_ID и TELEGRAM_API_HASH в .env")
    Path(settings.telegram_session).parent.mkdir(parents=True, exist_ok=True)
    return TelegramClient(settings.telegram_session, settings.telegram_api_id, settings.telegram_api_hash)


@asynccontextmanager
async def _authorized():
    """Подключение без интерактивного входа: в контейнере вводить телефон некому."""
    tg = client()
    await tg.connect()
    try:
        if not await tg.is_user_authorized():
            raise SystemExit("Telegram: нет сессии, выполните один раз "
                             "`docker compose run --rm worker telegram-login`")
        yield tg
    finally:
        await tg.disconnect()


async def _collect(limit_per_channel: int, history_days: int | None) -> int:
    state = _load_state()
    sent = 0
    async with _authorized() as tg:
        for channel in settings.telegram_channels:
            try:
                entity = await tg.get_entity(channel)
            except Exception as e:
                log.warning("channel %s: %s", channel, e)
                continue
            min_id = state.get(channel, 0)
            kwargs = {"limit": limit_per_channel, "min_id": min_id}
            newest = min_id
            try:
                async for msg in tg.iter_messages(entity, **kwargs):
                    newest = max(newest, msg.id)
                    text = msg.message or ""
                    images: list[str] = []
                    if isinstance(msg.media, MessageMediaPhoto):
                        data = await tg.download_media(msg, file=bytes, thumb=-1)
                        if data:
                            images.append(base64.b64encode(data).decode())
                    if not text and not images:
                        continue
                    fwd = None
                    if msg.fwd_from and msg.fwd_from.from_id is not None:
                        fwd = str(getattr(msg.fwd_from.from_id, "channel_id", None) or msg.fwd_from.from_name)
                    post = RawPost(
                        platform="telegram",
                        source_handle=channel,
                        source_title=getattr(entity, "title", None),
                        external_id=str(msg.id),
                        url=f"https://t.me/{channel}/{msg.id}",
                        published_at=msg.date,
                        text=text,
                        image_b64=images,
                        views=msg.views,
                        forwards=msg.forwards,
                        forwarded_from=fwd,
                    )
                    streams.publish_post(post)
                    sent += 1
            except FloodWaitError as e:
                log.warning("flood wait %s s on %s", e.seconds, channel)
                await asyncio.sleep(e.seconds + 1)
            state[channel] = newest
            _save_state(state)
            await asyncio.sleep(2)  # бережём лимиты
    return sent


def collect(limit_per_channel: int = 200) -> int:
    return asyncio.run(_collect(limit_per_channel, None))


def login() -> None:
    async def _run():
        async with client() as tg:
            me = await tg.get_me()
            print(f"Вход выполнен: {me.username or me.id}")
    asyncio.run(_run())
