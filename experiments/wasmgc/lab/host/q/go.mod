module lab.local/jitwasm

go 1.27.0

require modernc.org/jit/wasm v0.6.0

require (
	github.com/dustin/go-humanize v1.1.0 // indirect
	github.com/google/uuid v1.6.0 // indirect
	github.com/mattn/go-isatty v0.0.24 // indirect
	github.com/ncruces/go-strftime v1.1.0 // indirect
	github.com/remyoudompheng/bigfft v0.0.0-20230129092748-24d4a6f8daec // indirect
	golang.org/x/sys v0.49.0 // indirect
	lab.local/wasmgc v0.0.0
	modernc.org/goabi0 v0.2.1 // indirect
	modernc.org/jit/qbe v0.7.0 // indirect
	modernc.org/libc v1.82.12 // indirect
	modernc.org/libqbe v0.20.2 // indirect
	modernc.org/mathutil v1.7.1 // indirect
	modernc.org/memory v1.13.0 // indirect
	modernc.org/qbe v0.20.5 // indirect
	modernc.org/token v1.1.0 // indirect
)

replace lab.local/wasmgc => ../..
