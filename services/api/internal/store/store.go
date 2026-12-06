// Package store — доступ к PostgreSQL/PostGIS через пул соединений pgx.
package store

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"nearby/api/internal/quadtree"
)

// CellPrecision — точность хэша, с которой события хранятся в БД.
const CellPrecision = 12

var ErrNotFound = errors.New("not found")

type Store struct {
	Pool *pgxpool.Pool
	Tree *quadtree.Tree
}

func Open(ctx context.Context, dsn string) (*Store, error) {
	cfg, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, fmt.Errorf("parse DATABASE_URL: %w", err)
	}
	cfg.MaxConns = 16
	pool, err := pgxpool.NewWithConfig(ctx, cfg)
	if err != nil {
		return nil, err
	}
	if err := pool.Ping(ctx); err != nil {
		pool.Close()
		return nil, fmt.Errorf("ping database: %w", err)
	}
	return &Store{Pool: pool, Tree: quadtree.New(quadtree.Almaty)}, nil
}

func (s *Store) Close() { s.Pool.Close() }

// Event — событие в том виде, в каком его получает клиент.
type Event struct {
	ID            string     `json:"id"`
	Title         string     `json:"title"`
	Category      string     `json:"category"`
	Description   *string    `json:"description,omitempty"`
	StartsAt      time.Time  `json:"starts_at"`
	EndsAt        *time.Time `json:"ends_at,omitempty"`
	PlaceName     *string    `json:"place_name,omitempty"`
	Lat           float64    `json:"lat"`
	Lon           float64    `json:"lon"`
	GeoRadiusM    float32    `json:"geo_radius_m"`
	GeoConfidence float32    `json:"geo_confidence"`
	CellHash      string     `json:"cell_hash"`
	PriceMin      *float64   `json:"price_min,omitempty"`
	PriceMax      *float64   `json:"price_max,omitempty"`
	IsFree        *bool      `json:"is_free,omitempty"`
	TicketURL     *string    `json:"ticket_url,omitempty"`
	ImageURL      *string    `json:"image_url,omitempty"`
	Credibility   float32    `json:"credibility"`
	SourceCount   int        `json:"source_count"`
	DistanceM     *float64   `json:"distance_m,omitempty"`
}

const eventColumns = `
	e.id, e.title, e.category, e.description, e.starts_at, e.ends_at, e.place_name,
	ST_Y(e.geom), ST_X(e.geom), e.geo_radius_m, e.geo_confidence, e.cell_hash,
	e.price_min::float8, e.price_max::float8, e.is_free, e.ticket_url,
	e.credibility, e.source_count, e.image_url`

func scanEvent(row pgx.Row, extra ...any) (Event, error) {
	var e Event
	dest := []any{
		&e.ID, &e.Title, &e.Category, &e.Description, &e.StartsAt, &e.EndsAt, &e.PlaceName,
		&e.Lat, &e.Lon, &e.GeoRadiusM, &e.GeoConfidence, &e.CellHash,
		&e.PriceMin, &e.PriceMax, &e.IsFree, &e.TicketURL,
		&e.Credibility, &e.SourceCount, &e.ImageURL,
	}
	err := row.Scan(append(dest, extra...)...)
	return e, err
}

// Filter — параметры выборки событий для карты.
type Filter struct {
	From, To       time.Time
	BBox           *quadtree.Bounds
	Categories     []string
	MinCredibility float32
	FreeOnly       bool
	Query          string
	Limit          int
}

// args собирает позиционные параметры запроса.
type args struct{ v []any }

func (a *args) add(x any) string { a.v = append(a.v, x); return fmt.Sprintf("$%d", len(a.v)) }

func (f Filter) where(a *args) string {
	conds := []string{"e.status = 'active'"}
	// событие попадает в окно, если пересекается с ним по времени
	conds = append(conds, fmt.Sprintf("coalesce(e.ends_at, e.starts_at + interval '3 hours') >= %s", a.add(f.From)))
	conds = append(conds, fmt.Sprintf("e.starts_at <= %s", a.add(f.To)))
	if f.BBox != nil {
		conds = append(conds, fmt.Sprintf("e.geom && ST_MakeEnvelope(%s, %s, %s, %s, 4326)",
			a.add(f.BBox.MinLon), a.add(f.BBox.MinLat), a.add(f.BBox.MaxLon), a.add(f.BBox.MaxLat)))
	}
	if len(f.Categories) > 0 {
		conds = append(conds, fmt.Sprintf("e.category = ANY(%s)", a.add(f.Categories)))
	}
	if f.MinCredibility > 0 {
		conds = append(conds, fmt.Sprintf("e.credibility >= %s", a.add(f.MinCredibility)))
	}
	if f.FreeOnly {
		conds = append(conds, "e.is_free IS TRUE")
	}
	if q := strings.TrimSpace(f.Query); q != "" {
		p := a.add("%" + q + "%")
		conds = append(conds, fmt.Sprintf("(e.title ILIKE %s OR e.description ILIKE %s OR e.place_name ILIKE %s)", p, p, p))
	}
	return strings.Join(conds, " AND ")
}

func (s *Store) ListEvents(ctx context.Context, f Filter) ([]Event, error) {
	if f.Limit <= 0 || f.Limit > 2000 {
		f.Limit = 500
	}
	a := &args{}
	q := fmt.Sprintf(`SELECT %s FROM events e WHERE %s ORDER BY e.starts_at LIMIT %s`,
		eventColumns, f.where(a), a.add(f.Limit))
	rows, err := s.Pool.Query(ctx, q, a.v...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Event{}
	for rows.Next() {
		e, err := scanEvent(rows)
		if err != nil {
			return nil, err
		}
		out = append(out, e)
	}
	return out, rows.Err()
}

// SourcePost — публикация, из которой собрано событие.
type SourcePost struct {
	PostID      string    `json:"post_id"`
	Platform    string    `json:"platform"`
	Handle      string    `json:"handle"`
	URL         *string   `json:"url,omitempty"`
	PublishedAt time.Time `json:"published_at"`
	Excerpt     string    `json:"excerpt"`
	Similarity  *float32  `json:"similarity,omitempty"`
}

type EventDetail struct {
	Event
	Sources []SourcePost `json:"sources"`
}

func (s *Store) GetEvent(ctx context.Context, id string) (*EventDetail, error) {
	e, err := scanEvent(s.Pool.QueryRow(ctx,
		fmt.Sprintf(`SELECT %s FROM events e WHERE e.id = $1`, eventColumns), id))
	if errors.Is(err, pgx.ErrNoRows) {
		return nil, ErrNotFound
	}
	if err != nil {
		return nil, err
	}
	rows, err := s.Pool.Query(ctx, `
		SELECT p.id, s.platform, s.handle, p.url, p.published_at, left(p.text, 400), ep.similarity
		FROM event_posts ep
		JOIN raw_posts p ON p.id = ep.post_id
		JOIN sources s ON s.id = p.source_id
		WHERE ep.event_id = $1
		ORDER BY p.published_at`, id)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	d := &EventDetail{Event: e, Sources: []SourcePost{}}
	for rows.Next() {
		var sp SourcePost
		if err := rows.Scan(&sp.PostID, &sp.Platform, &sp.Handle, &sp.URL, &sp.PublishedAt, &sp.Excerpt, &sp.Similarity); err != nil {
			return nil, err
		}
		d.Sources = append(d.Sources, sp)
	}
	return d, rows.Err()
}

// HeatCell — агрегат по ячейке квадродерева для теплокарты.
type HeatCell struct {
	Cell   string  `json:"cell"`
	Lat    float64 `json:"lat"`
	Lon    float64 `json:"lon"`
	Count  int     `json:"count"`
	Weight float64 `json:"weight"`
}

// Heatmap агрегирует события по префиксу хэша: уровень детализации
// задаётся точностью (чем меньше, тем крупнее ячейки). Индекс по
// cell_hash с text_pattern_ops делает такую группировку дешёвой.
func (s *Store) Heatmap(ctx context.Context, f Filter, precision int) ([]HeatCell, error) {
	if precision < 1 || precision > CellPrecision {
		return nil, fmt.Errorf("precision must be 1..%d", CellPrecision)
	}
	a := &args{}
	q := fmt.Sprintf(`
		SELECT left(e.cell_hash, %s) AS cell, count(*), sum(0.3 + 0.7 * e.credibility)
		FROM events e WHERE %s GROUP BY cell`, a.add(precision), f.where(a))
	rows, err := s.Pool.Query(ctx, q, a.v...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []HeatCell{}
	for rows.Next() {
		var c HeatCell
		if err := rows.Scan(&c.Cell, &c.Count, &c.Weight); err != nil {
			return nil, err
		}
		if c.Lat, c.Lon, err = s.Tree.Center(c.Cell); err != nil {
			return nil, err
		}
		out = append(out, c)
	}
	return out, rows.Err()
}

// Nearby ищет события в радиусе от точки в два шага: сначала дешёвый
// фильтр по блоку 3×3 ячеек квадродерева (индекс по строке), затем
// точная проверка расстояния в PostGIS.
func (s *Store) Nearby(ctx context.Context, lat, lon, radiusM float64, f Filter) ([]Event, error) {
	p := s.Tree.PrecisionForRadius(radiusM)
	if p > CellPrecision {
		p = CellPrecision
	}
	center, err := s.Tree.Encode(lat, lon, p)
	if err != nil {
		return nil, err
	}
	block, err := quadtree.Block(center)
	if err != nil {
		return nil, err
	}
	a := &args{}
	where := f.where(a)
	pt := fmt.Sprintf("ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography", a.add(lon), a.add(lat))
	q := fmt.Sprintf(`
		SELECT %s, ST_Distance(e.geom::geography, %s) AS dist
		FROM events e
		WHERE %s AND left(e.cell_hash, %s) = ANY(%s)
		  AND ST_DWithin(e.geom::geography, %s, %s)
		ORDER BY dist LIMIT 200`,
		eventColumns, pt, where, a.add(p), a.add(block), pt, a.add(radiusM))
	rows, err := s.Pool.Query(ctx, q, a.v...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Event{}
	for rows.Next() {
		var d float64
		e, err := scanEvent(rows, &d)
		if err != nil {
			return nil, err
		}
		e.DistanceM = &d
		out = append(out, e)
	}
	return out, rows.Err()
}

// TimeBucket — число событий по дням для шкалы времени.
type TimeBucket struct {
	Day   time.Time `json:"day"`
	Count int       `json:"count"`
}

func (s *Store) Timeline(ctx context.Context, f Filter) ([]TimeBucket, error) {
	a := &args{}
	q := fmt.Sprintf(`
		SELECT date_trunc('day', e.starts_at AT TIME ZONE 'Asia/Almaty') AS d, count(*)
		FROM events e WHERE %s GROUP BY d ORDER BY d`, f.where(a))
	rows, err := s.Pool.Query(ctx, q, a.v...)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []TimeBucket{}
	for rows.Next() {
		var b TimeBucket
		if err := rows.Scan(&b.Day, &b.Count); err != nil {
			return nil, err
		}
		out = append(out, b)
	}
	return out, rows.Err()
}

// Burst — аномальный всплеск упоминаний в ячейке.
type Burst struct {
	ID       int64     `json:"id"`
	Cell     string    `json:"cell"`
	Hour     time.Time `json:"hour"`
	Mentions int       `json:"mentions"`
	Expected float32   `json:"expected"`
	ZScore   float32   `json:"z_score"`
	Lat      float64   `json:"lat"`
	Lon      float64   `json:"lon"`
	Summary  *string   `json:"summary,omitempty"`
}

func (s *Store) Bursts(ctx context.Context, since time.Time) ([]Burst, error) {
	rows, err := s.Pool.Query(ctx, `
		SELECT id, cell_hash, hour, mentions, expected, z_score, ST_Y(center), ST_X(center), summary
		FROM bursts WHERE hour >= $1 ORDER BY z_score DESC LIMIT 100`, since)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	out := []Burst{}
	for rows.Next() {
		var b Burst
		if err := rows.Scan(&b.ID, &b.Cell, &b.Hour, &b.Mentions, &b.Expected, &b.ZScore, &b.Lat, &b.Lon, &b.Summary); err != nil {
			return nil, err
		}
		out = append(out, b)
	}
	return out, rows.Err()
}

// Stats — сводка для шапки интерфейса.
type Stats struct {
	Events     int `json:"events"`
	Upcoming   int `json:"upcoming"`
	Posts      int `json:"posts"`
	Sources    int `json:"sources"`
	PostsToday int `json:"posts_today"`
}

func (s *Store) Stats(ctx context.Context) (Stats, error) {
	var st Stats
	err := s.Pool.QueryRow(ctx, `
		SELECT
		  (SELECT count(*) FROM events WHERE status = 'active'),
		  (SELECT count(*) FROM events WHERE status = 'active' AND starts_at >= now()),
		  (SELECT count(*) FROM raw_posts),
		  (SELECT count(*) FROM sources),
		  (SELECT count(*) FROM raw_posts WHERE collected_at >= now() - interval '24 hours')`).
		Scan(&st.Events, &st.Upcoming, &st.Posts, &st.Sources, &st.PostsToday)
	return st, err
}
