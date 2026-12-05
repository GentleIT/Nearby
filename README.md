# Nearby — ГИС агрегации событий Алматы

Дипломный проект: «Разработка геоинформационной системы агрегации событий на основе ИИ-обработки неструктурированных публикаций социальных сетей».

Система собирает публикации о городских событиях из Telegram-каналов, Instagram, Threads и сайтов-афиш. Claude извлекает из текста и афиш структурированное событие. Гибридный геокодер переводит нечёткие описания мест («у фонтана на Арбате») в координаты с оценкой уверенности. Дубликаты одного события из разных источников объединяются, для каждого события считается достоверность. Результат показан на интерактивной карте с теплокартой, шкалой времени, детектором всплесков и ИИ-ассистентом.

> Старый код, написанный вручную, сохранён отдельно: тег `handwritten-v1` и архив `Nearby_OLD_handwritten_code_2026-12-05.zip`. Идея квадродерева перенесена из него в новые модули `quadtree`.

## Архитектура

```
Telegram ─┐                                  ┌─ Go API (REST + WebSocket) ── React + MapLibre
Instagram ┤  Python-сборщики → Redis Streams │        ▲
Threads ──┤        → конвейер (worker)  ─────┼─ PostgreSQL 16 + PostGIS + pgvector + pg_trgm
Сайты ────┘   предфильтр → Claude → геокод   │        ▲
              → эмбеддинги → дедупликация    └─ RAG-ассистент (FastAPI, Claude)
              → достоверность → всплески
```

| Каталог | Что внутри |
|---|---|
| `db/` | Образ PostgreSQL с PostGIS и pgvector, миграции, газетир мест Алматы |
| `services/api/` | Ядро API на Go: события, теплокарта по квадродереву, шкала времени, «рядом со мной», всплески, WebSocket |
| `services/pipeline/` | Python: сборщики, ИИ-конвейер, детектор всплесков, RAG-чат, тесты |
| `web/` | Веб-клиент: React + MapLibre GL, подложка OpenFreeMap |

## Ключевые алгоритмы

- **Квадродерево** с префиксным свойством (ячейка 12-го уровня ≈ 10×11 м). Код ячейки хранится в `events.cell_hash`. Теплокарта строится как `GROUP BY left(cell_hash, p)`, блоки для дедупликации — по префиксу 6-го уровня (≈ 620 м).
- **Геокодирование**: каскад «газетир → словарь улиц рус./каз. из OSM + Photon → Nominatim». Кандидаты группируются в кластеры согласных (ближе 300 м), побеждает кластер с наибольшим весом. Уверенность `conf = w_src · s_match · share · exp(−spread/500 м)` плюс 0,05 за каждого согласного кандидата, где share — доля веса кластера. Радиус неопределённости показан на карте кругом.
- **Сходство событий**: `0,5·cos(эмбеддинги) + 0,25·exp(−расстояние/300 м) + 0,25·exp(−|Δt|/2 ч)`. От 0,80 события объединяются, в серой зоне 0,65–0,80 решает LLM-арбитр.
- **Достоверность**: `1 − Π(1 − r_s·q_s)` по независимым источникам (репост считается одним источником). Репутация источника — бета-биномиальное сглаживание по подтверждённым событиям.
- **Всплески**: z-оценка Пуассона по ячейке 7-го уровня относительно того же часа недели за 4 недели. Срабатывает при z > 3 и n ≥ 3.

## Запуск через Docker

1. Установите и запустите Docker Desktop.
2. `copy .env.example .env` и заполните ключи (ниже, что где взять).
3. `docker compose up --build`
4. Откройте http://localhost:8081.

Сервис `init` один раз применит миграции и загрузит газетир. `worker` обрабатывает очередь, `collector` собирает публикации каждые 15 минут, `pipeline-api` отвечает в чате.

Без ключей сайты-афиши (sxodim) собираются и раскладываются на карту сразу: их разметка schema.org разбирается без LLM. Демонстрационные посты из соцсетей (нужен ключ Claude):

```
docker compose run --rm worker demo-load
```

Первый вход в Telegram (один раз, спросит код из приложения Telegram):

```
docker compose run --rm worker telegram-login
```

## Запуск без Docker (разработка)

Нужны PostgreSQL 16 с PostGIS и pgvector и Redis (проще поднять только их: `docker compose up db redis`). Redis снаружи Docker слушает порт 16379: 6379 на Windows часто попадает в диапазон, зарезервированный Hyper-V.

```
cd services/pipeline
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
ant auth login   # или задайте ANTHROPIC_API_KEY в .env
.venv\Scripts\python -m nearby_pipeline migrate
.venv\Scripts\python -m nearby_pipeline seed-places
.venv\Scripts\python -m nearby_pipeline demo-load
.venv\Scripts\python -m nearby_pipeline worker
.venv\Scripts\python -m nearby_pipeline serve
```

```
cd services/api
go run ./cmd/api
```

```
cd web
npm install
npm run dev     # http://localhost:5173, /api проксируется на :8080
```

Тесты: `go test ./...` в `services/api` и `python -m pytest` в `services/pipeline`. Квадродерево в Go и Python проверяется на одних и тех же эталонных векторах.

## Ключи и источники

| Переменная | Где взять |
|---|---|
| `ANTHROPIC_API_KEY` | Claude Console. Локально можно не задавать, а выполнить `ant auth login`. В Docker ключ обязателен |
| `LLM_MODEL` | По умолчанию `claude-opus-5-5`; при недоступности модели API автоматически переключается на запасную (server-side fallback) |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | https://my.telegram.org → API development tools |
| `TELEGRAM_CHANNELS` | Публичные каналы-афиши Алматы через запятую, без @ |
| `THREADS_ACCESS_TOKEN` | Meta for Developers; публичный поиск требует одобрения `threads_keyword_search` |
| `INSTAGRAM_ACCESS_TOKEN`, `INSTAGRAM_USER_ID` | Instagram Graph API, Business/Creator-аккаунт и App Review. Лимит: 30 уникальных хештегов за 7 дней |
| `SITE_LISTING_URLS` | Страницы списков событий. Сборщик соблюдает robots.txt, делает паузу 4 с между запросами и берёт только разметку schema.org/Event |

Источник без ключей пропускается, система работает на остальных.

## Ограничения

- Координаты в газетире (`db/seed/places_almaty.json`) приблизительные. Перед защитой их стоит сверить по карте.
- Публичный Nominatim разрешает не больше одного запроса в секунду. Для нагрузки нужен свой экземпляр (`NOMINATIM_URL`).
- Стоимость: каждая прошедшая предфильтр публикация — один вызов Claude. Модель и уровень усилий задаются в `LLM_MODEL` и `LLM_EFFORT`.
