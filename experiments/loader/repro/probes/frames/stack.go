package frames

//go:noinline
func Outer(d int, host func(int) int, note func(int)) int {
	defer note(1)
	return host(d) + 5
}

//go:noinline
func Inner(d int, capture func(), note func(int), fail bool) int {
	defer note(2)
	return recurse(d, capture, note, fail)
}

//go:noinline
func recurse(d int, capture func(), note func(int), fail bool) int {
	var pad [1024]byte
	pad[d&1023] = byte(d + 5)
	defer note(10 + d)
	if d == 0 {
		capture()
		if fail {
			panic(8321)
		}
		return int(pad[d&1023])
	}
	return recurse(d-1, capture, note, fail) + int(pad[d&1023])
}

//go:noinline
func LoopRecover() (r int) {
	for i := 0; i < 2; i++ {
		defer func() {
			if v := recover(); v != nil {
				r = v.(int)
			}
		}()
	}
	panic(801)
}
