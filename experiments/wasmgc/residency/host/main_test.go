package main

import (
	"bytes"
	"encoding/binary"
	"testing"
)

func TestOperand(t *testing.T) {
	header := []byte("\x00asm\x01\x00\x00\x00")
	needle := constI32(increment)
	w := bytes.Join([][]byte{header, {0, 6}, needle, {10, 6}, needle}, nil)
	off, err := operandOffset(w)
	if err != nil || off != 19 {
		t.Fatalf("%d %v", off, err)
	}
	for _, delta := range []uint32{0, 1, 31, 32, 63, 127} {
		out := variant(w, off, delta)
		if !bytes.Equal(w[:off], out[:off]) {
			t.Fatal("changed metadata")
		}
		var got uint32
		for i, v := range out[off:] {
			got |= (uint32(v) & 127) << (7 * i)
		}
		if got != increment+delta {
			t.Fatalf("changed wrong operand %d", got)
		}
	}
	for _, b := range [][]byte{w[:7], w[:len(w)-1], append(bytes.Clone(w), w[16:]...), append(bytes.Clone(header), 10, 128)} {
		if _, err := operandOffset(b); err == nil {
			t.Fatal("expected rejection")
		}
	}
	var n [5]byte
	if binary.PutUvarint(n[:], uint64(increment)) != 5 || !bytes.Equal(n[:], needle[1:]) {
		t.Fatal("operand encoding")
	}
}

func TestModel(t *testing.T) {
	if hash := iterate(123, 0, 4096*3); hash != 1295462523 || int32(iterate(hash, 0, 4096*3)) != -1100062597 {
		t.Fatal("model mismatch")
	}
	if iterate(123, 0, 93) == iterate(123, 1, 93) {
		t.Fatal("insensitive to changed arithmetic")
	}
}
