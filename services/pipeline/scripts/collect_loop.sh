#!/bin/sh
# Цикл сбора для контейнера collector: все источники, затем поиск всплесков.
INTERVAL="${COLLECT_INTERVAL_SECONDS:-900}"
while true; do
  for src in sites telegram threads instagram; do
    python -m nearby_pipeline collect "$src" || echo "collect $src failed"
  done
  python -m nearby_pipeline bursts || echo "bursts failed"
  sleep "$INTERVAL"
done
