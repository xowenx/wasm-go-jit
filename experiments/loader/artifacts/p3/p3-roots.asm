dyn/roots.Hold STEXT size=159 align=0x0 args=0x18 locals=0x20 funcid=0x0
	0x000e 00014 (<lab>/work/lab/roots/refs.go:6)	FUNCDATA	$1, gclocals·/QwBxPlr0CJ8Ngr9ZtoOGw==(SB)
	0x001e 00030 (<lab>/work/lab/roots/refs.go:7)	PCDATA	$1, $1
	0x0020 00032 (<lab>/work/lab/roots/refs.go:7)	CALL	CX
	0x002f 00047 (<lab>/work/lab/roots/refs.go:8)	PCDATA	$1, $2
	0x002f 00047 (<lab>/work/lab/roots/refs.go:8)	CALL	AX
	0x0041 00065 (<lab>/work/lab/roots/refs.go:9)	PCDATA	$1, $3
	0x0041 00065 (<lab>/work/lab/roots/refs.go:9)	CALL	CX
	0x0071 00113 (<lab>/work/lab/roots/refs.go:10)	PCDATA	$1, $4
	0x0071 00113 (<lab>/work/lab/roots/refs.go:10)	CALL	runtime.gopanic(SB)
	0x0077 00119 (<lab>/work/lab/roots/refs.go:6)	PCDATA	$1, $-1
	0x0086 00134 (<lab>/work/lab/roots/refs.go:6)	CALL	runtime.morestack_noctxt(SB)
dyn/roots.Drop STEXT size=105 align=0x0 args=0x18 locals=0x10 funcid=0x0
	0x000e 00014 (<lab>/work/lab/roots/refs.go:16)	FUNCDATA	$1, gclocals·yr4yLQlPnRVKirpHM7hJfw==(SB)
	0x0019 00025 (<lab>/work/lab/roots/refs.go:17)	PCDATA	$1, $1
	0x0019 00025 (<lab>/work/lab/roots/refs.go:17)	CALL	CX
	0x0038 00056 (<lab>/work/lab/roots/refs.go:19)	PCDATA	$1, $2
	0x0038 00056 (<lab>/work/lab/roots/refs.go:19)	CALL	AX
	0x0044 00068 (<lab>/work/lab/roots/refs.go:16)	PCDATA	$1, $-1
	0x0053 00083 (<lab>/work/lab/roots/refs.go:16)	CALL	runtime.morestack_noctxt(SB)
dyn/roots.Store STEXT size=66 align=0x0 args=0x10 locals=0x8 funcid=0x0
	0x000a 00010 (<lab>/work/lab/roots/refs.go:24)	FUNCDATA	$1, gclocals·J26BEvPExEQhJvjp9E8Whg==(SB)
	0x000a 00010 (<lab>/work/lab/roots/refs.go:24)	CMPL	runtime.writeBarrier(SB), $0
	0x0016 00022 (<lab>/work/lab/roots/refs.go:24)	CALL	runtime.gcWriteBarrier2(SB)
	0x0027 00039 (<lab>/work/lab/roots/refs.go:24)	PCDATA	$1, $-1
	0x0031 00049 (<lab>/work/lab/roots/refs.go:24)	CALL	runtime.morestack_noctxt(SB)
	rel 12+4 t=R_PCREL runtime.writeBarrier+-1
	rel 23+4 t=R_CALL runtime.gcWriteBarrier2+0
