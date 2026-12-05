"""Командная строка конвейера: python -m nearby_pipeline <команда>."""
from __future__ import annotations

import argparse
import json
import logging
import socket
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]


def cmd_migrate(_: argparse.Namespace) -> None:
    from .db import connect

    with connect() as conn:
        for f in sorted((REPO / "db" / "migrations").glob("*.sql")):
            conn.execute(f.read_text(encoding="utf-8"))
            print(f"applied {f.name}")
        conn.commit()


def cmd_seed_places(_: argparse.Namespace) -> None:
    from . import quadtree
    from .db import connect

    places = json.loads((REPO / "db" / "seed" / "places_almaty.json").read_text(encoding="utf-8"))
    with connect() as conn:
        for p in places:
            conn.execute(
                """
                INSERT INTO places (name, aliases, kind, geom, cell_hash, source)
                VALUES (%s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326), %s, 'seed')
                ON CONFLICT (name) DO UPDATE SET aliases = EXCLUDED.aliases, geom = EXCLUDED.geom,
                    cell_hash = EXCLUDED.cell_hash
                """,
                (p["name"], p["aliases"], p.get("kind"), p["lon"], p["lat"], quadtree.encode(p["lat"], p["lon"])),
            )
        conn.commit()
    print(f"seeded {len(places)} places")


def cmd_seed_streets(_: argparse.Namespace) -> None:
    from . import streets

    m = streets.download()
    streets.save(m)
    print(f"saved {len(m)} street names to {streets.PATH}")


def cmd_demo_load(_: argparse.Namespace) -> None:
    from . import streams
    from .models import RawPost

    now = datetime.now(timezone.utc)
    n = 0
    for i, line in enumerate((REPO / "services" / "pipeline" / "samples" / "demo_posts.jsonl").read_text(encoding="utf-8").splitlines()):
        if not line.strip():
            continue
        d = json.loads(line)
        streams.publish_post(RawPost(
            platform=d["platform"], source_handle=d["source_handle"], external_id=f"demo-{i}",
            published_at=now - timedelta(hours=d.get("hours_ago", 1)), text=d["text"],
            forwarded_from=d.get("forwarded_from"),
        ))
        n += 1
    print(f"queued {n} demo posts")


def cmd_worker(args: argparse.Namespace) -> None:
    from . import processor, streams
    from .db import connect

    consumer = args.name or socket.gethostname()
    log = logging.getLogger("worker")
    log.info("worker %s waiting for posts", consumer)
    for msg_id, post in streams.consume(consumer):
        with connect() as conn:
            try:
                out = processor.process(conn, post, use_network=not args.offline)
                conn.commit()
                log.info("%s %s/%s -> %s %s %s", msg_id, post.platform, post.external_id, out.status,
                         out.event_id or "", out.detail or "")
                streams.ack(msg_id)
            except Exception:
                conn.rollback()
                log.exception("failed to process %s", msg_id)  # останется в pending и будет повторён


def cmd_collect(args: argparse.Namespace) -> None:
    from .collectors import meta, sites, telegram

    fn = {"telegram": telegram.collect, "sites": sites.collect,
          "threads": meta.collect_threads, "instagram": meta.collect_instagram}[args.source]
    print(f"queued {fn()} posts from {args.source}")


def cmd_telegram_login(_: argparse.Namespace) -> None:
    from .collectors import telegram

    telegram.login()


def cmd_bursts(_: argparse.Namespace) -> None:
    from . import bursts
    from .db import connect

    with connect() as conn:
        print(json.dumps(bursts.detect(conn), ensure_ascii=False, indent=2))
        print(f"reputation updated for {bursts.update_reputations(conn)} sources")


def cmd_serve(args: argparse.Namespace) -> None:
    import uvicorn

    uvicorn.run("nearby_pipeline.api:app", host="0.0.0.0", port=args.port)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    p = argparse.ArgumentParser(prog="nearby_pipeline")
    sub = p.add_subparsers(required=True)
    sub.add_parser("migrate", help="применить SQL-миграции").set_defaults(fn=cmd_migrate)
    sub.add_parser("seed-places", help="загрузить газетир Алматы").set_defaults(fn=cmd_seed_places)
    sub.add_parser("seed-streets", help="скачать словарь улиц Алматы из OSM (Overpass)").set_defaults(fn=cmd_seed_streets)
    sub.add_parser("demo-load", help="поставить в очередь демонстрационные посты").set_defaults(fn=cmd_demo_load)
    w = sub.add_parser("worker", help="обрабатывать очередь публикаций")
    w.add_argument("--name")
    w.add_argument("--offline", action="store_true", help="без Nominatim и LLM-арбитра")
    w.set_defaults(fn=cmd_worker)
    c = sub.add_parser("collect", help="собрать публикации из источника")
    c.add_argument("source", choices=["telegram", "sites", "threads", "instagram"])
    c.set_defaults(fn=cmd_collect)
    sub.add_parser("telegram-login", help="первый вход в Telegram").set_defaults(fn=cmd_telegram_login)
    sub.add_parser("bursts", help="поиск всплесков и пересчёт репутации").set_defaults(fn=cmd_bursts)
    s = sub.add_parser("serve", help="HTTP-сервис чата (RAG)")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
