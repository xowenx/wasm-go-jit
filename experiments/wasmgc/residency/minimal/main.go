package main

import (
	"context"
	"fmt"
	"os"
	"strconv"
)

func check(err error) {
	if err != nil {
		panic(err)
	}
}

func add(ctx context.Context, x uint32) uint32 {
	check(ctx.Err())
	return x + 1
}

func main() {
	b, err := os.ReadFile(os.Args[1])
	check(err)
	n, err := strconv.ParseUint(os.Args[2], 10, 32)
	check(err)
	if len(b) < 8 {
		panic("short input")
	}
	answer := run(context.Background(), b, uint32(n), os.Args[3])
	if answer != uint32(n)+1 {
		panic(fmt.Errorf("call returned %d", answer))
	}
	fmt.Println(answer)
}
