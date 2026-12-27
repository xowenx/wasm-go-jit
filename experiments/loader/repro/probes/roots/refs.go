package roots

type Blob = [257]uint64

//go:noinline
func Hold(factory func() *Blob, wait func(), same func(*Blob) bool) uint64 {
	p := factory()
	wait()
	if !same(p) {
		panic("different object")
	}
	return p[0] ^ p[80] ^ p[256]
}

//go:noinline
func Drop(factory func() *Blob, wait func(), same func(*Blob) bool) uint64 {
	p := factory()
	value := p[0] ^ p[80] ^ p[256]
	wait()
	return value
}

//go:noinline
func Store(dst **Blob, value *Blob) { *dst = value }
