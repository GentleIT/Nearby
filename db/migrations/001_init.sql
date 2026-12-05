-- Схема ГИС агрегации событий Алматы.
-- Выполняется автоматически при первом старте контейнера postgres
-- (docker-entrypoint-initdb.d) или вручную: psql -f 001_init.sql

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Источники: каналы, аккаунты, сайты. reputation = r_s из модели достоверности.
CREATE TABLE IF NOT EXISTS sources (
    id          BIGSERIAL PRIMARY KEY,
    platform    TEXT NOT NULL CHECK (platform IN ('telegram', 'threads', 'instagram', 'site', 'manual')),
    handle      TEXT NOT NULL,
    title       TEXT,
    reputation  REAL NOT NULL DEFAULT 0.5 CHECK (reputation BETWEEN 0 AND 1),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (platform, handle)
);

-- Сырые публикации. id = ULID (сортируется по времени).
CREATE TABLE IF NOT EXISTS raw_posts (
    id              TEXT PRIMARY KEY,
    source_id       BIGINT NOT NULL REFERENCES sources(id),
    external_id     TEXT NOT NULL,
    url             TEXT,
    published_at    TIMESTAMPTZ NOT NULL,
    text            TEXT NOT NULL DEFAULT '',
    media_urls      TEXT[] NOT NULL DEFAULT '{}',
    views           INTEGER,
    forwards        INTEGER,
    forwarded_from  TEXT,           -- исходный источник при пересылке
    collected_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    status          TEXT NOT NULL DEFAULT 'new'
                    CHECK (status IN ('new', 'skipped', 'extracted', 'merged', 'failed')),
    UNIQUE (source_id, external_id)
);
CREATE INDEX IF NOT EXISTS raw_posts_published_idx ON raw_posts (published_at DESC);

-- Результат LLM-извлечения для каждой публикации.
CREATE TABLE IF NOT EXISTS extractions (
    post_id        TEXT PRIMARY KEY REFERENCES raw_posts(id) ON DELETE CASCADE,
    is_event       BOOLEAN NOT NULL,
    title          TEXT,
    category       TEXT,
    description    TEXT,
    place_text     TEXT,
    place_hints    TEXT[] NOT NULL DEFAULT '{}',
    starts_at      TIMESTAMPTZ,
    ends_at        TIMESTAMPTZ,
    price_min      NUMERIC,
    price_max      NUMERIC,
    is_free        BOOLEAN,
    ticket_url     TEXT,
    language       TEXT,
    completeness   REAL,            -- q_s: доля заполненных ключевых полей
    model          TEXT NOT NULL,
    raw_json       JSONB NOT NULL,
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- array_to_string помечена STABLE, а для генерируемого столбца нужна IMMUTABLE-функция.
CREATE OR REPLACE FUNCTION place_search_text(name TEXT, aliases TEXT[]) RETURNS TEXT
    LANGUAGE sql IMMUTABLE PARALLEL SAFE
    AS $$ SELECT lower(name || ' ' || array_to_string(aliases, ' ')) $$;

-- Газетир Алматы: площадки и ориентиры с синонимами.
CREATE TABLE IF NOT EXISTS places (
    id          BIGSERIAL PRIMARY KEY,
    name        TEXT NOT NULL,
    aliases     TEXT[] NOT NULL DEFAULT '{}',
    kind        TEXT,
    address     TEXT,
    geom        GEOMETRY(Point, 4326) NOT NULL,
    cell_hash   TEXT NOT NULL,
    source      TEXT NOT NULL DEFAULT 'seed',
    verified    BOOLEAN NOT NULL DEFAULT false,
    search_text TEXT GENERATED ALWAYS AS (place_search_text(name, aliases)) STORED,
    UNIQUE (name)
);
CREATE INDEX IF NOT EXISTS places_geom_idx ON places USING gist (geom);
CREATE INDEX IF NOT EXISTS places_trgm_idx ON places USING gin (search_text gin_trgm_ops);

-- Объединённые события — то, что видит пользователь на карте.
CREATE TABLE IF NOT EXISTS events (
    id              TEXT PRIMARY KEY,           -- ULID
    title           TEXT NOT NULL,
    category        TEXT NOT NULL DEFAULT 'other',
    description     TEXT,
    starts_at       TIMESTAMPTZ NOT NULL,
    ends_at         TIMESTAMPTZ,
    place_name      TEXT,
    place_id        BIGINT REFERENCES places(id),
    geom            GEOMETRY(Point, 4326) NOT NULL,
    geo_radius_m    REAL NOT NULL DEFAULT 50,
    geo_confidence  REAL NOT NULL DEFAULT 0,
    geo_method      TEXT,
    cell_hash       TEXT NOT NULL,              -- ячейка квадродерева (точность 12)
    price_min       NUMERIC,
    price_max       NUMERIC,
    is_free         BOOLEAN,
    ticket_url      TEXT,
    embedding       vector(384),
    credibility     REAL NOT NULL DEFAULT 0,
    source_count    INTEGER NOT NULL DEFAULT 0,
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled', 'hidden')),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS events_geom_idx ON events USING gist (geom);
CREATE INDEX IF NOT EXISTS events_starts_idx ON events (starts_at);
CREATE INDEX IF NOT EXISTS events_cell_idx ON events (cell_hash text_pattern_ops);
CREATE INDEX IF NOT EXISTS events_embedding_idx ON events USING hnsw (embedding vector_cosine_ops);

-- Связь события с исходными публикациями.
CREATE TABLE IF NOT EXISTS event_posts (
    event_id    TEXT NOT NULL REFERENCES events(id) ON DELETE CASCADE,
    post_id     TEXT NOT NULL REFERENCES raw_posts(id) ON DELETE CASCADE,
    similarity  REAL,
    added_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (event_id, post_id)
);

-- Почасовая активность по ячейкам квадродерева (точность 7) для поиска всплесков.
CREATE TABLE IF NOT EXISTS cell_activity (
    cell_hash   TEXT NOT NULL,
    hour        TIMESTAMPTZ NOT NULL,
    mentions    INTEGER NOT NULL DEFAULT 0,
    expected    REAL,
    z_score     REAL,
    PRIMARY KEY (cell_hash, hour)
);

-- Обнаруженные всплески.
CREATE TABLE IF NOT EXISTS bursts (
    id          BIGSERIAL PRIMARY KEY,
    cell_hash   TEXT NOT NULL,
    hour        TIMESTAMPTZ NOT NULL,
    mentions    INTEGER NOT NULL,
    expected    REAL NOT NULL,
    z_score     REAL NOT NULL,
    center      GEOMETRY(Point, 4326) NOT NULL,
    summary     TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (cell_hash, hour)
);

-- Ручная разметка для оценки качества (gold standard).
CREATE TABLE IF NOT EXISTS annotations (
    post_id     TEXT PRIMARY KEY REFERENCES raw_posts(id) ON DELETE CASCADE,
    is_event    BOOLEAN NOT NULL,
    title       TEXT,
    starts_at   TIMESTAMPTZ,
    lat         DOUBLE PRECISION,
    lon         DOUBLE PRECISION,
    cluster_key TEXT,               -- одинаковый ключ = одно и то же событие
    annotator   TEXT,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);
