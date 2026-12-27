package bridge

import (
	"fmt"
	"runtime"
	"strings"
)

// CheckFunction checks the concrete dispatcher. For execution evidence pair this
// with the result of Call and a diagnostic stack sampled inside a callback.
func CheckFunction(mode string, fn Function) error {
	want := map[string]string{
		"L-I": "*interpreter.callEngine",
		"L-C": "*wazevo.callEngine",
		"W-C": "*wazevo.callEngine",
		"L-Q": "*wasm.function",
	}[mode]
	if got := fmt.Sprintf("%T", fn); got != want || want == "" {
		return fmt.Errorf("%s dispatcher %s, want %s", mode, got, want)
	}
	return nil
}

// CallbackStack samples the calling goroutine. Only use this in diagnostic
// runs, from a host callback or a Wazevo listener reached by running the guest.
func CallbackStack(mode string) (string, error) {
	buf := make([]byte, 64<<10)
	n := runtime.Stack(buf, false)
	stack := string(buf[:n])
	var want []string
	switch mode {
	case "W-C", "L-C":
		want = []string{"wazevo.(*callEngine).callWithStack"}
	case "L-I":
		want = []string{"interpreter.(*callEngine).callGoFunc"}
	case "L-Q":
		want = []string{"rt.Xhostcall", "rt.Yhostcall", "modernc.org/jit/qbe/jit", "module.ssa.", "qbe.(*Function).CallABI0"}
	default:
		return stack, fmt.Errorf("unknown mode %q", mode)
	}
	for _, s := range want {
		if !strings.Contains(stack, s) {
			return stack, fmt.Errorf("%s callback stack missing %q", mode, s)
		}
	}
	return stack, nil
}
