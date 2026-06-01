package ulid

import (
	"crypto/rand"
	"fmt"
	"time"
)

func GetTimeStamp() {
	time := time.Now()

	fmt.Println(time.Unix()) // 1780300768 - 1 Jun
}

func GetEncode() {
	slice := make([]byte, 16)
	rand.Read(slice) // [216 50 93 185 89 33 209 104 192 32 145 138 217 134 26 113]

	fmt.Println(slice)
}
