"""Очередь сырых публикаций на Redis Streams и канал уведомлений для WebSocket."""
from __future__ import annotations

import json
import logging
from typing import Iterator

import redis

from .config import settings
from .models import RawPost

log = logging.getLogger(__name__)

STREAM = "nearby:raw_posts"
GROUP = "pipeline"
EVENTS_CHANNEL = "nearby:events"   # тот же канал слушает Go-API (internal/httpapi/hub.go)

_client: redis.Redis | None = None


def client() -> redis.Redis:
    global _client
    if _client is None:
        _client = redis.Redis.from_url(settings.redis_url, decode_responses=True)
    return _client


def publish_post(post: RawPost) -> str:
    return client().xadd(STREAM, {"post": post.model_dump_json()}, maxlen=100_000, approximate=True)


def ensure_group() -> None:
    try:
        client().xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    except redis.ResponseError as e:
        if "BUSYGROUP" not in str(e):
            raise


def consume(consumer: str, block_ms: int = 5000, count: int = 8) -> Iterator[tuple[str, RawPost]]:
    """Бесконечно читает сообщения группы. Сначала дочитывает свои неподтверждённые."""
    ensure_group()
    r = client()
    pending_first = True
    while True:
        start = "0" if pending_first else ">"
        resp = r.xreadgroup(GROUP, consumer, {STREAM: start}, count=count, block=block_ms)
        if not resp or not resp[0][1]:
            if pending_first:
                pending_first = False
            continue
        for msg_id, fields in resp[0][1]:
            try:
                yield msg_id, RawPost.model_validate_json(fields["post"])
            except Exception:  # битое сообщение не должно останавливать конвейер
                log.exception("bad message %s", msg_id)
                ack(msg_id)


def ack(msg_id: str) -> None:
    client().xack(STREAM, GROUP, msg_id)


def notify_event(event_id: str, kind: str) -> None:
    client().publish(EVENTS_CHANNEL, json.dumps({"type": kind, "id": event_id}))
