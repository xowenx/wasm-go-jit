package vb

//go:noinline
func adjust(x uint32) uint32 { return x*0x9e3779b1 + 107 }

//go:noinline
func Eval(x uint32) uint32 {
	const lut = "abcDEF!@"
	return adjust(x) + uint32(lut[x&7])
}
