dyn/spin.Loop STEXT nosplit size=38 align=0x0 args=0x10 locals=0x0 funcid=0x0
	0x0000 00000 (<lab>/work/lab/spin/spin.go:4)	TEXT	dyn/spin.Loop(SB), NOSPLIT|NOFRAME|ABIInternal, $0-16
	0x0000 00000 (<lab>/work/lab/spin/spin.go:4)	FUNCDATA	$0, gclocals·g5+hNtRBP6YXNjfog7aZjQ==(SB)
	0x0000 00000 (<lab>/work/lab/spin/spin.go:4)	FUNCDATA	$1, gclocals·g5+hNtRBP6YXNjfog7aZjQ==(SB)
	0x0000 00000 (<lab>/work/lab/spin/spin.go:4)	FUNCDATA	$5, dyn/spin.Loop.arginfo1(SB)
	0x0000 00000 (<lab>/work/lab/spin/spin.go:4)	FUNCDATA	$6, dyn/spin.Loop.argliveinfo(SB)
	0x0000 00000 (<lab>/work/lab/spin/spin.go:4)	PCDATA	$3, $1
	0x0000 00000 (<lab>/work/lab/spin/spin.go:5)	JMP	32
	0x0002 00002 (<lab>/work/lab/spin/spin.go:6)	MOVQ	$6364136223846793005, CX
	0x000c 00012 (<lab>/work/lab/spin/spin.go:6)	IMULQ	CX, AX
	0x0010 00016 (<lab>/work/lab/spin/spin.go:6)	MOVQ	$1442695040888963407, DX
	0x001a 00026 (<lab>/work/lab/spin/spin.go:6)	ADDQ	DX, AX
	0x001d 00029 (<lab>/work/lab/spin/spin.go:5)	DECQ	BX
	0x0020 00032 (<lab>/work/lab/spin/spin.go:5)	TESTQ	BX, BX
	0x0023 00035 (<lab>/work/lab/spin/spin.go:5)	JHI	2
	0x0025 00037 (<lab>/work/lab/spin/spin.go:8)	RET
