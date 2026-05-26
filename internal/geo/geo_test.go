package geo

import (
	"fmt"
	"testing"
	"time"
)

func TestHashNeighbours(t *testing.T) {
	timeStart := time.Now()

	Area := struct {
		width  float64
		length float64
	}{
		width:  15,
		length: 15,
	}
	fmt.Println("{x y}:", Area)

	user := User{
		Name: "Edward",
		Position: Position{
			X: 0,
			Y: 0,
		},
	}

	options := GetOptions(0, 0, 0)

	for ix := 0.0; ix <= Area.width; ix++ {
		for iy := 0.0; iy <= Area.length; iy++ {
			user.Position.X = ix
			user.Position.Y = iy

			hash := options.GetHashFromCoords(user.Position)
			neisRune := options.FindHashNeighbours(user.Position)
			neisString := make([]string, 0, 8)
			for _, neis := range neisRune {
				neisString = append(neisString, string(neis))
			}
			fmt.Printf("Find: x: %v, y: %v | hash: %v, neis: %v\n", user.Position.X, user.Position.Y, string(hash), neisString)
		}
	}
	fmt.Println(time.Since(timeStart).Seconds())
}

/*
	Problems:
		GetHashFromCoords()
			idk why but when I print all the hash combinations sometimes I can get 3
		FindHashNeighbours()
*/
