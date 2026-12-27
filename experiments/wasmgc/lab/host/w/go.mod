module lab.local/wazevo

go 1.27.0

require github.com/tetratelabs/wazero v1.12.0

require (
	golang.org/x/sys v0.44.0 // indirect
	lab.local/wasmgc v0.0.0
)

replace lab.local/wasmgc => ../..
