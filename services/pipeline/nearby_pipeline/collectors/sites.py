"""Сборщик сайтов-афиш (sxodim.com, ticketon.kz и др.).

Публичного API у этих сайтов нет, поэтому сборщик:
- проверяет robots.txt и ходит не чаще раза в несколько секунд;
- со страницы списка собирает ссылки на страницы событий того же домена;
- на странице события читает разметку schema.org Event (JSON-LD), если она есть.
Сохраняются только факты события и ссылка на оригинал.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import httpx
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from ..config import settings
from ..models import RawPost
from .. import streams

log = logging.getLogger(__name__)

USER_AGENT = "nearby-diploma-bot/0.1 (+research project)"
DELAY_S = 4.0
EVENT_TYPES = {"Event", "MusicEvent", "TheaterEvent", "ExhibitionEvent", "ComedyEvent", "SportsEvent",
               "Festival", "EducationEvent", "ChildrensEvent", "DanceEvent", "ScreeningEvent", "SocialEvent"}
# эвристика ссылок на страницы событий: путь из 2+ сегментов, без служебных разделов
LINK_RE = re.compile(r"^/(?!.*/?(?:article|news|login|auth|search|static|api)(?:/|$))[\w-]+/[\w-]+/[\w-]+/?$")


def _robots(base: str, http: httpx.Client) -> RobotFileParser:
    rp = RobotFileParser()
    try:
        r = http.get(urljoin(base, "/robots.txt"))
        rp.parse(r.text.splitlines() if r.status_code == 200 else [])
    except httpx.HTTPError:
        rp.parse([])
    return rp


def parse_breadcrumbs(html: str) -> list[str]:
    """Названия разделов из schema.org BreadcrumbList: «Алматы › Stand Up › …»."""
    for node in HTMLParser(html).css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(data, dict) and data.get("@type") == "BreadcrumbList":
            items = sorted(data.get("itemListElement", []), key=lambda x: x.get("position", 0))
            return [str(i.get("name", "")) for i in items if isinstance(i, dict)]
    return []


def parse_jsonld_events(html: str) -> list[dict]:
    """Все объекты schema.org Event из JSON-LD страницы."""
    out = []
    for node in HTMLParser(html).css('script[type="application/ld+json"]'):
        try:
            data = json.loads(node.text())
        except (json.JSONDecodeError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            item = stack.pop()
            if isinstance(item, dict):
                t = item.get("@type")
                types = set(t) if isinstance(t, list) else {t}
                if types & EVENT_TYPES:
                    out.append(item)
                stack.extend(v for v in item.get("@graph", []) if isinstance(v, dict))
            elif isinstance(item, list):
                stack.extend(item)
    return out


def event_links(html: str, base: str) -> list[str]:
    host = urlparse(base).netloc
    seen, out = set(), []
    for a in HTMLParser(html).css("a[href]"):
        href = urljoin(base, a.attributes.get("href") or "")
        u = urlparse(href)
        if u.netloc != host or not LINK_RE.match(u.path) or href in seen:
            continue
        seen.add(href)
        out.append(href.split("#")[0])
    return out


def collect(max_pages_per_site: int = 40) -> int:
    sent = 0
    with httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT}, follow_redirects=True) as http:
        for listing in settings.site_listing_urls:
            host = urlparse(listing).netloc
            rp = _robots(listing, http)
            if not rp.can_fetch(USER_AGENT, listing):
                log.warning("robots.txt запрещает %s", listing)
                continue
            try:
                page = http.get(listing)
                page.raise_for_status()
            except httpx.HTTPError as e:
                log.warning("listing %s: %s", listing, e)
                continue
            links = [u for u in event_links(page.text, listing) if rp.can_fetch(USER_AGENT, u)][:max_pages_per_site]
            for url in links:
                time.sleep(DELAY_S)
                try:
                    r = http.get(url)
                    r.raise_for_status()
                except httpx.HTTPError as e:
                    log.info("skip %s: %s", url, e)
                    continue
                crumbs = parse_breadcrumbs(r.text)
                for ev in parse_jsonld_events(r.text):
                    if not ev.get("startDate") or not ev.get("name"):
                        continue
                    if crumbs:
                        ev["_breadcrumbs"] = crumbs  # раздел афиши → категория события
                    streams.publish_post(RawPost(
                        platform="site",
                        source_handle=host,
                        external_id=f"{url}#{ev.get('startDate')}",
                        url=url,
                        published_at=datetime.now(timezone.utc),
                        text=f"{ev.get('name')}\n{ev.get('description') or ''}"[:2000],
                        structured=ev,
                    ))
                    sent += 1
    return sent
