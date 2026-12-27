# P15-I · 无运行时 Go 编译器的 WasmGC 解释器基线

**本次观察到 Go GC 可以在同一宿主内保活、区分和回收真实 WasmGC 对象的底层存储。** 宿主执行时没有加载 Go 插件或启动外部编译器。固定版本的解释器有两项限制，一元递归的简写编码被拒绝，trap 后部分临时根会保留到后续清扫。

[路线与下一轮实验](../README.md) · [任务书](../AGENT_PROMPT.md) · [P14 原始实验](../../loader/next/README.md)

## 复跑

从仓库根目录执行。需要 Python 3 和能满足 [go.mod](go.mod) 的 Go 工具链。首次获取模块需要联网或已有模块缓存。脚本显式使用本地工具链、`CGO_ENABLED=0` 与 `GOWORK=off`，在临时目录构建宿主和生成输入，不改写 P14 存档。

```sh
python3 -B experiments/wasmgc/interpreter/run.py
python3 -B experiments/wasmgc/interpreter/run.py --trace --v8 --stress
```

第二条命令增加三个独立检查。`--trace` 需要 Linux strace 和 ptrace 权限，只追踪一次已构建宿主的执行。`--v8` 需要支持 WasmGC 的 Node.js，独立运行两种 nodes 编码。`--stress` 额外运行 10 轮 `GOGC=10 GODEBUG=gccheckmark=1` 并故意改错一份临时副本的第一个预期值，要求在 case 0 失败。显式选择的检查不可用会报错。仅以仓库内的可信样例运行。

## 怎么读结果

**1. 输入与执行模式。** [run.py](run.py) 校验 P14 摘要，复制原始 [cases.py](../../loader/next/p14/cases.py) 到临时树并核对生成的摘要。宿主使用 [固定 fork](go.mod) 的 `NewRuntimeConfigInterpreter` 和 `CoreFeaturesGC`。`CompileModule` 由 Wasm 解释器准备执行。宿主依赖图中没有 `plugin`、`runtime/cgo` 或 `cmd/compile`。程序以 `PATH=/nonexistent` 和 `GOMAXPROCS=4` 启动。进程追踪可以排除这次执行另起工具进程，无法单独证明机器上没有 SDK，也无法仅凭进程数判断是否有进程内 JIT。

**2. MoonBit 原件和派生件。** [main.go](main.go) 分别加载 [442 B 原件](../../loader/next/artifacts/p14/original.wasm) 和 [472 B 派生件](../../loader/next/artifacts/p14/trap.wasm)，每个模块在两个实例之间交错执行 1,602 条调用。派生件的 `trap_access(32)`、`trap_access(-1)` 必须产生 bounds trap，之后重新读取合法索引。关闭左实例，释放宿主持有的最后一个左实例引用，保留 runtime、已编译模块及右实例。重用名称创建新实例，核对两侧全部 32 个单元。

**3. 如何观测 Go GC。** 该版本用 [Go 对象字段](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/wasm/gc_heap.go#L5-L85) 连接 struct 与 array，并用 [GCRoots](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/wasm/store.go#L1015-L1077) 把 tagged 值关联到强引用。调用 `used` 后，根表仅有顶层 struct，数组由字段保活。[observe.go](observe.go) 用反射只读已导出的字段，为两个 `[]any` 底层数组首元素建立 `weak.Pointer[any]`。观测代码不把整数转回地址，不改动根表。强制 GC 后，活跃侧两个弱引用均有效，退役侧两个均失效。这是对底层存储可达性的白盒观察，依赖该 fork 的布局。不能据此声称 `Close` 本身强制释放、对象头或 RSS 已回收，或 Go 保证 10 次 GC 内弱引用必定清空。

**4. 同一实例中的环。** [nodes.wat](../../shadow-stack/nodes.wat) 先形成 A → B → A，再依次只持有 A、只持有 B、丢弃所有局部根。原始 [nodes.wasm](../../shadow-stack/nodes.wasm) 的类型段首项为单个自引用 struct。[规范允许一元递归简写](https://github.com/WebAssembly/spec/blob/7296ef2a49f97948933a429d754ef3beb4a132ac/document/core/binary/types.rst#L127-L133)。[该解码器](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/wasm/binary/section.go#L26-L59) 对简写使用已读类型数作为上界，首个字段自引用被拒绝。把此结论单列为 `KNOWN-REJECT`，没有将原件计为通过。

另生成一个独立的 249 B 对照，仅将类型段开头 `01 12 03 5f` 改为 `01 14 03 4e 01 5f`，即更新段长并显式包裹单成员 rec。其余字节不变。[V8](reference.mjs) 对两种输入均通过六个观测点、返回值、hash、512 次 trap 和恢复检查。[Go 解释器](cycle.go) 运行显式版本，phase 1–4 中活环跨 GC 存活，phase 5 两个局部引用都已清空，根表仍有 2 项。正常返回后根表为 0，两个节点的字段存储弱引用均失效。此时实例仍然可调用。这里的强制 GC 在 host callback 和调用之间发生。

**5. 异常路径。** 同一实例连续执行 `probe(5, 1)`。每次创建两个互指节点并在第一个 callback 之前触发 `unreachable`。只通过宿主读根表，不插入成功的 guest 调用。第 1 次后根数为 2，强制 Go GC 后仍可见两份存储。第 511 次后达到 1,022 项，第 512 次后为 2 项，下一次正常调用返回后为 0。结合 [返回与 recover 路径](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/engine/interpreter/interpreter.go#L772-L801)、[分配处的 GCMaybeSweep](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/engine/interpreter/interpreter.go#L4743-L4756) 及 [1,024 项触发条件](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/wasm/store.go#L1035-L1077)，可解释为 trap 跳过了正常返回清扫，下一次达到分配阈值时清扫。这组测量展示延迟保留，不能证明无界泄漏，也没有给出字节上限。一个根就可能保活大对象图。

## 2026-12-27 UTC 复跑记录

Linux amd64，Go 1.27.5，Python 3.12.14，Node.js 24.22.3，strace 6.13。依赖已缓存，以 `GOPROXY=off` 执行全部选项。另通过 `go mod verify`、`go mod tidy -diff`、`go vet -mod=readonly ./...` 与 gofmt 检查。

```text
PASS V8 v24.22.3 nodes.wasm traps=512 recovery=42 hash=-1100062597
PASS V8 v24.22.3 explicit-rec.wasm traps=512 recovery=42 hash=-1100062597
go version go1.27.5 linux/amd64
PASS build CGO_ENABLED=0 deps_without=plugin,runtime/cgo,cmd/compile
PASS engine=interpreter bytes=442 cases=1602 bounds_traps=0 reinstantiate=true isolated_cells=32 weak_retired=2/2 weak_live=2/2
PASS engine=interpreter bytes=472 cases=1602 bounds_traps=2 reinstantiate=true isolated_cells=32 weak_retired=2/2 weak_live=2/2
KNOWN-REJECT nodes=implicit-rec stage=decode error="section type: unknown type index 0 in field[1]"
PASS nodes=explicit-rec phase5_roots=2 normal_return_roots=0 weak_cleared=2/2 traps=512 first_roots=2 peak_roots=1022 peak_at=511 last_roots=2 recovery_roots=0
PASS trace host_execve=1 other_exec=0 child_processes=0
PASS stress rounds=10 distinct_outputs=1
PASS negative_control rejected_wrong_expected_value_at_case=0
```

本轮只验证功能、观测根的生命周期和宿主依赖，没有做耗时排名、通用规范认证、并发安全或无轮询抢占验证。P14 原调用模型之外的错误码、指令和递归类型都要单独验证。
