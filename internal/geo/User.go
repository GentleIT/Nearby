package geo

import (
	"time"
)

type Position struct {
	X float64
	Y float64
}

type User struct {
	Name     string
	Position Position // should be not null
	Hash     string   // All users while walking should // hash can be like this: always GetHashFromCoords(Position...)
	// hash was []rune format before
}

type Post struct { // data types <--
	// hash     []run
	Id         int
	Hash       string
	Created_at time.Time
	Owner      string
	Title      string
	Content    string
}
