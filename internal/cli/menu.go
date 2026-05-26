package cli

import (
	"fmt"

	"Nearby/internal/db"
	"Nearby/internal/geo"
)

func MainMenu() {
	var name string
	var x, y float64

	var title string
	var msg string

	fmt.Println("User, what is your name?")
	fmt.Scan(&name)
	fmt.Println("Where are you now in coordinates?")
	fmt.Scan(&x, &y)

	user := geo.User{
		Name:     name,
		Position: geo.Position{X: x, Y: y},
		Hash:     geo.GetOptions(0, 0, 0).GetHashFromCoords(geo.Position{X: x, Y: y}),
	}

	fmt.Printf("User %v from position %v is in hash(%v)\n", user.Name, user.Position, user.Hash)

	fmt.Println("If you want to write the post. Create title and message!")
	fmt.Print("title: ")
	fmt.Scan(&title)
	fmt.Print("message: ")
	fmt.Scan(&msg)

	_, rslt := db.CreatePost(user, title, msg)
	fmt.Println("Let's check if your post is in database!")
	fmt.Println(rslt)
}
