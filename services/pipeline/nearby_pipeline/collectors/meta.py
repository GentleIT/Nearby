"""Сборщики Threads и Instagram через официальные API Meta.

Threads: эндпоинт keyword_search. Без одобренного разрешения
threads_keyword_search поиск идёт только по собственным постам аккаунта.
Instagram: Hashtag Search (Business/Creator аккаунт, App Review), лимит —
30 уникальных хэштегов за скользящие 7 дней.
"""
from __future__ import annotations

import logging
from datetime import datetime

import httpx

from ..config import settings
from ..models import RawPost
from .. import streams

log = logging.getLogger(__name__)

THREADS_API = "https://graph.threads.net/v1.0"
GRAPH_API = "https://graph.facebook.com/v21.0"


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00").replace("+0000", "+00:00"))


def collect_threads(limit: int = 50) -> int:
    if not settings.threads_token:
        log.warning("THREADS_ACCESS_TOKEN не задан — пропускаю Threads")
        return 0
    sent = 0
    with httpx.Client(timeout=30) as http:
        for kw in settings.threads_keywords:
            r = http.get(f"{THREADS_API}/keyword_search", params={
                "q": kw, "search_type": "RECENT", "limit": limit,
                "fields": "id,text,timestamp,permalink,username,media_url",
                "access_token": settings.threads_token,
            })
            if r.status_code != 200:
                log.warning("threads %r: %s %s", kw, r.status_code, r.text[:200])
                continue
            for item in r.json().get("data", []):
                streams.publish_post(RawPost(
                    platform="threads",
                    source_handle=item.get("username") or "threads",
                    external_id=item["id"],
                    url=item.get("permalink"),
                    published_at=_ts(item["timestamp"]),
                    text=item.get("text") or "",
                    media_urls=[item["media_url"]] if item.get("media_url") else [],
                ))
                sent += 1
    return sent


def collect_instagram(limit: int = 50) -> int:
    if not (settings.instagram_token and settings.instagram_user_id):
        log.warning("INSTAGRAM_ACCESS_TOKEN / INSTAGRAM_USER_ID не заданы — пропускаю Instagram")
        return 0
    sent = 0
    base = {"user_id": settings.instagram_user_id, "access_token": settings.instagram_token}
    with httpx.Client(timeout=30) as http:
        for tag in settings.instagram_hashtags[:30]:
            r = http.get(f"{GRAPH_API}/ig_hashtag_search", params={**base, "q": tag})
            if r.status_code != 200 or not r.json().get("data"):
                log.warning("instagram #%s: %s %s", tag, r.status_code, r.text[:200])
                continue
            tag_id = r.json()["data"][0]["id"]
            r = http.get(f"{GRAPH_API}/{tag_id}/recent_media", params={
                **base, "limit": limit, "fields": "id,caption,media_url,permalink,timestamp",
            })
            if r.status_code != 200:
                continue
            for item in r.json().get("data", []):
                streams.publish_post(RawPost(
                    platform="instagram",
                    source_handle=f"#{tag}",
                    external_id=item["id"],
                    url=item.get("permalink"),
                    published_at=_ts(item["timestamp"]),
                    text=item.get("caption") or "",
                    media_urls=[item["media_url"]] if item.get("media_url") else [],
                ))
                sent += 1
    return sent
