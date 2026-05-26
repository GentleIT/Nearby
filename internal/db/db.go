package db

import (
	"database/sql"
	"fmt"

	"Nearby/internal/geo"
	// _ "github.com/jackc/pgx/v5/stdlib"
)

// For future: Not good that I save my password and login in there and not in environment variables
func ConnectToDB() *sql.DB {
	var dsn = "postgres://postgres:postgres@localhost:5432/Nearby_db?sslmode=disable"
	var db, err = sql.Open("pgx", dsn)

	if err != nil {
		fmt.Println("db error:", err)
	}
	fmt.Println(db)
	return db
}

func SendPostToDb(post *geo.Post) sql.Result {
	db := ConnectToDB()
	defer db.Close()

	query := "INSERT INTO posts (hash, owner_name, title, content) VALUES ($1, $2, $3, $4) RETURNING id"

	id, err := db.Exec(query, post.Hash, post.Owner, post.Title, post.Content)
	if err != nil {
		fmt.Println(err)
	}
	fmt.Println("db: post's been sent to db")
	return id
} // Should I somehow save id in some map? But this map doesnt make any sense if it will wipe itself after every run
// Or should I return post id to save this id in another column or some other data variant to save posts belonging to user?

func GetPostsDb() ([]geo.Post, error) {
	db := ConnectToDB()
	defer db.Close()

	query := "SELECT * FROM posts"
	posts := make([]geo.Post, 0, 100)

	rows, err := db.Query(query)
	if err != nil {
		return nil, err
	}
	defer rows.Close()

	for rows.Next() {
		postRow := geo.Post{}
		if err := rows.Scan(&postRow.Id, &postRow.Hash, &postRow.Created_at, &postRow.Owner, &postRow.Title, &postRow.Content); err != nil {
			return nil, err
		}

		posts = append(posts, postRow)
	}

	return posts, nil
}

func GetPostDbById() (*sql.Row, error) {
	db := ConnectToDB()
	defer db.Close()

	query := "SELECT id, hash, created_at, owner_name, title, content"

	row := db.QueryRow(query)

	return row, nil
}

// id, hash, created_at(From Postgre), owner_name, title, content
func CreatePost(u geo.User, title, msg string) (*geo.Post, sql.Result) {
	newPost := geo.Post{
		Hash:    u.Hash,
		Owner:   u.Name,
		Title:   title,
		Content: msg,
	}
	// Here should be the function that sends new post to a default store of all the posts. Store should be in fact a db.

	return &newPost, SendPostToDb(&newPost)
}
