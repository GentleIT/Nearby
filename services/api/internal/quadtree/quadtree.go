// Package quadtree — пространственный индекс системы: развитие квадродерева
// из ручного проекта Nearby (GetHashFromCoords / FindHashNeighbours).
//
// Область (по умолчанию — Алматы) рекурсивно делится на четыре квадранта:
//
//	a | b      a — верхний левый,  b — верхний правый,
//	--+--      c — нижний левый,   d — нижний правый.
//	c | d
//
// Хэш ячейки — строка из символов a..d длиной precision. У него есть
// префиксное свойство: ячейка "abc" лежит внутри "ab", поэтому выборку по
// крупной ячейке можно делать запросом cell_hash LIKE 'ab%'.
//
// В отличие от первой версии, вычисления ведутся в целочисленных координатах
// ячейки (x, y). Это убирает ошибки «лучей» при поиске соседей на границах
// и дробных размерах ячейки.
package quadtree

import (
	"errors"
	"fmt"
	"math"
)

// Bounds — прямоугольник в градусах WGS84.
type Bounds struct {
	MinLat, MinLon, MaxLat, MaxLon float64
}

// Almaty — рабочая область по умолчанию: город с Медеу и Шымбулаком.
// Ширина ≈ 40 км, высота ≈ 44 км. При точности 12 ячейка ≈ 10 × 11 м,
// при точности 7 — ≈ 320 × 350 м.
var Almaty = Bounds{MinLat: 43.05, MinLon: 76.70, MaxLat: 43.45, MaxLon: 77.20}

// MaxPrecision ограничивает глубину дерева: 2^24 ячеек по стороне хватает
// с запасом (доли метра для Алматы) и помещается в uint32.
const MaxPrecision = 24

var ErrOutside = errors.New("quadtree: point is outside bounds")

// Tree — квадродерево над заданной областью.
type Tree struct {
	B Bounds
}

// New создаёт дерево. Для Алматы: quadtree.New(quadtree.Almaty).
func New(b Bounds) *Tree { return &Tree{B: b} }

// Contains проверяет, лежит ли точка в области (верхняя и правая границы включены).
func (t *Tree) Contains(lat, lon float64) bool {
	return lat >= t.B.MinLat && lat <= t.B.MaxLat && lon >= t.B.MinLon && lon <= t.B.MaxLon
}

// Cell возвращает целочисленные координаты ячейки: x растёт на восток,
// y — на север, оба в диапазоне [0, 2^precision).
func (t *Tree) Cell(lat, lon float64, precision int) (x, y uint32, err error) {
	if precision < 1 || precision > MaxPrecision {
		return 0, 0, fmt.Errorf("quadtree: precision %d out of range 1..%d", precision, MaxPrecision)
	}
	if !t.Contains(lat, lon) {
		return 0, 0, ErrOutside
	}
	n := float64(uint32(1) << precision)
	fx := (lon - t.B.MinLon) / (t.B.MaxLon - t.B.MinLon) * n
	fy := (lat - t.B.MinLat) / (t.B.MaxLat - t.B.MinLat) * n
	x, y = clamp(fx, n), clamp(fy, n)
	return x, y, nil
}

func clamp(f, n float64) uint32 {
	if f >= n { // точка на правой/верхней границе попадает в последнюю ячейку
		f = n - 1
	}
	if f < 0 {
		f = 0
	}
	return uint32(f)
}

// Encode возвращает хэш ячейки, в которую попадает точка.
func (t *Tree) Encode(lat, lon float64, precision int) (string, error) {
	x, y, err := t.Cell(lat, lon, precision)
	if err != nil {
		return "", err
	}
	return hashFromCell(x, y, precision), nil
}

// hashFromCell переводит (x, y) в строку: на каждом уровне берётся
// очередной старший бит x (лево/право) и y (низ/верх).
func hashFromCell(x, y uint32, precision int) string {
	out := make([]byte, precision)
	for i := 0; i < precision; i++ {
		shift := uint(precision - 1 - i)
		right := (x>>shift)&1 == 1
		up := (y>>shift)&1 == 1
		switch {
		case up && !right:
			out[i] = 'a'
		case up && right:
			out[i] = 'b'
		case !up && !right:
			out[i] = 'c'
		default:
			out[i] = 'd'
		}
	}
	return string(out)
}

// CellFromHash — обратное преобразование хэша в (x, y).
func CellFromHash(hash string) (x, y uint32, err error) {
	if len(hash) == 0 || len(hash) > MaxPrecision {
		return 0, 0, fmt.Errorf("quadtree: bad hash length %d", len(hash))
	}
	for i := 0; i < len(hash); i++ {
		x <<= 1
		y <<= 1
		switch hash[i] {
		case 'a':
			y |= 1
		case 'b':
			x |= 1
			y |= 1
		case 'c':
		case 'd':
			x |= 1
		default:
			return 0, 0, fmt.Errorf("quadtree: bad symbol %q in hash", hash[i])
		}
	}
	return x, y, nil
}

// Decode возвращает границы ячейки по её хэшу.
func (t *Tree) Decode(hash string) (Bounds, error) {
	x, y, err := CellFromHash(hash)
	if err != nil {
		return Bounds{}, err
	}
	n := float64(uint32(1) << len(hash))
	w := (t.B.MaxLon - t.B.MinLon) / n
	h := (t.B.MaxLat - t.B.MinLat) / n
	return Bounds{
		MinLon: t.B.MinLon + float64(x)*w,
		MaxLon: t.B.MinLon + float64(x+1)*w,
		MinLat: t.B.MinLat + float64(y)*h,
		MaxLat: t.B.MinLat + float64(y+1)*h,
	}, nil
}

// Center — центр ячейки.
func (t *Tree) Center(hash string) (lat, lon float64, err error) {
	b, err := t.Decode(hash)
	if err != nil {
		return 0, 0, err
	}
	return (b.MinLat + b.MaxLat) / 2, (b.MinLon + b.MaxLon) / 2, nil
}

// Neighbours возвращает до 8 соседних ячеек того же уровня
// (на краю области их меньше). Порядок: по строкам сверху вниз, слева направо.
func Neighbours(hash string) ([]string, error) {
	x, y, err := CellFromHash(hash)
	if err != nil {
		return nil, err
	}
	p := len(hash)
	n := int64(1) << p
	out := make([]string, 0, 8)
	for dy := int64(1); dy >= -1; dy-- {
		for dx := int64(-1); dx <= 1; dx++ {
			if dx == 0 && dy == 0 {
				continue
			}
			nx, ny := int64(x)+dx, int64(y)+dy
			if nx < 0 || ny < 0 || nx >= n || ny >= n {
				continue
			}
			out = append(out, hashFromCell(uint32(nx), uint32(ny), p))
		}
	}
	return out, nil
}

// Block возвращает ячейку и всех её соседей — «блок» для поиска
// кандидатов при дедупликации и для запроса «события рядом».
func Block(hash string) ([]string, error) {
	nb, err := Neighbours(hash)
	if err != nil {
		return nil, err
	}
	return append([]string{hash}, nb...), nil
}

// Parent — ячейка уровнем выше (префикс).
func Parent(hash string) string {
	if len(hash) <= 1 {
		return ""
	}
	return hash[:len(hash)-1]
}

// PrecisionForRadius подбирает уровень, на котором ячейка не меньше
// заданного радиуса: тогда блок 3×3 гарантированно покрывает круг поиска.
func (t *Tree) PrecisionForRadius(radiusM float64) int {
	const mPerDeg = 111_320.0
	midLat := (t.B.MinLat + t.B.MaxLat) / 2 * math.Pi / 180
	h := (t.B.MaxLat - t.B.MinLat) * mPerDeg
	w := (t.B.MaxLon - t.B.MinLon) * mPerDeg * math.Cos(midLat)
	side := math.Min(h, w)
	p := 1
	for p < MaxPrecision && side/float64(uint32(1)<<(p+1)) >= radiusM {
		p++
	}
	return p
}
