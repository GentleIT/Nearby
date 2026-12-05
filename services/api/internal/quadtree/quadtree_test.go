package quadtree

import (
	"slices"
	"testing"
)

// Общие тестовые векторы: те же значения проверяет Python-порт
// (services/pipeline/tests/test_quadtree.py), чтобы хэши совпадали.
// Значения сверены с рекурсивным делением пополам из исходного Nearby.
var vectors = []struct {
	name      string
	lat, lon  float64
	precision int
	want      string
}{
	{"center of area", 43.25, 76.95, 3, "bcc"},
	{"upper-left corner", 43.45, 76.70, 4, "aaaa"},
	{"lower-right corner", 43.05, 77.20, 4, "dddd"},
	{"lower-left corner", 43.05, 76.70, 2, "cc"},
	{"panfilov park", 43.2587, 76.9535, 6, "bcccca"},
	{"republic square p12", 43.2382, 76.9453, 12, "cbbbbdcddaab"},
}

func TestEncodeVectors(t *testing.T) {
	tr := New(Almaty)
	for _, v := range vectors {
		got, err := tr.Encode(v.lat, v.lon, v.precision)
		if err != nil {
			t.Fatalf("%s: %v", v.name, err)
		}
		if got != v.want {
			t.Errorf("%s: Encode = %q, want %q", v.name, got, v.want)
		}
	}
}

func TestDecodeContainsPoint(t *testing.T) {
	tr := New(Almaty)
	lat, lon := 43.2382, 76.9453 // площадь Республики
	for p := 1; p <= 16; p++ {
		h, err := tr.Encode(lat, lon, p)
		if err != nil {
			t.Fatal(err)
		}
		b, err := tr.Decode(h)
		if err != nil {
			t.Fatal(err)
		}
		if lat < b.MinLat || lat > b.MaxLat || lon < b.MinLon || lon > b.MaxLon {
			t.Errorf("p=%d: point outside its cell %+v", p, b)
		}
	}
}

func TestPrefixProperty(t *testing.T) {
	tr := New(Almaty)
	h12, _ := tr.Encode(43.2333, 76.9767, 12)
	h7, _ := tr.Encode(43.2333, 76.9767, 7)
	if h12[:7] != h7 {
		t.Errorf("prefix of %q is not %q", h12, h7)
	}
	if Parent(h7) != h7[:6] {
		t.Errorf("Parent(%q) = %q", h7, Parent(h7))
	}
}

func TestRoundTripCell(t *testing.T) {
	for _, h := range []string{"a", "d", "abcd", "dddcba", "cabbadcdabcd"} {
		x, y, err := CellFromHash(h)
		if err != nil {
			t.Fatal(err)
		}
		if got := hashFromCell(x, y, len(h)); got != h {
			t.Errorf("round trip %q -> (%d,%d) -> %q", h, x, y, got)
		}
	}
}

func TestNeighboursInterior(t *testing.T) {
	// При точности 2 сетка 4×4. Ячейка (1,1) = "cb" имеет 8 соседей.
	got, err := Neighbours("cb")
	if err != nil {
		t.Fatal(err)
	}
	want := []string{"ac", "ad", "bc", "ca", "cc", "cd", "da", "dc"}
	slices.Sort(got)
	slices.Sort(want)
	if !slices.Equal(got, want) {
		t.Errorf("Neighbours(cb) = %v, want %v", got, want)
	}
}

func TestNeighboursCornerAndEdge(t *testing.T) {
	corner, _ := Neighbours("aa") // верхний левый угол сетки 4×4
	if len(corner) != 3 {
		t.Errorf("corner should have 3 neighbours, got %v", corner)
	}
	edge, _ := Neighbours("ab") // верхний край
	if len(edge) != 5 {
		t.Errorf("edge should have 5 neighbours, got %v", edge)
	}
}

func TestNeighboursAreAdjacent(t *testing.T) {
	tr := New(Almaty)
	h, _ := tr.Encode(43.26, 76.94, 10)
	b0, _ := tr.Decode(h)
	nb, _ := Neighbours(h)
	if len(nb) != 8 {
		t.Fatalf("want 8 neighbours, got %d", len(nb))
	}
	const eps = 1e-9
	for _, n := range nb {
		b, _ := tr.Decode(n)
		touchX := b.MaxLon >= b0.MinLon-eps && b.MinLon <= b0.MaxLon+eps
		touchY := b.MaxLat >= b0.MinLat-eps && b.MinLat <= b0.MaxLat+eps
		if !touchX || !touchY {
			t.Errorf("%s is not adjacent to %s", n, h)
		}
	}
}

func TestOutside(t *testing.T) {
	tr := New(Almaty)
	if _, err := tr.Encode(51.16, 71.47, 5); err != ErrOutside { // Астана
		t.Errorf("want ErrOutside, got %v", err)
	}
	if _, err := tr.Encode(43.25, 76.95, 0); err == nil {
		t.Error("precision 0 must fail")
	}
}

func TestPrecisionForRadius(t *testing.T) {
	tr := New(Almaty)
	p := tr.PrecisionForRadius(500)
	b, _ := tr.Decode(repeat('c', p))
	hM := (b.MaxLat - b.MinLat) * 111_320
	if hM < 500 {
		t.Errorf("cell height %.0f m < 500 m at p=%d", hM, p)
	}
}

func repeat(c byte, n int) string {
	out := make([]byte, n)
	for i := range out {
		out[i] = c
	}
	return string(out)
}

func BenchmarkEncode(b *testing.B) {
	tr := New(Almaty)
	for i := 0; i < b.N; i++ {
		_, _ = tr.Encode(43.2587, 76.9535, 12)
	}
}
