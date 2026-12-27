# P16 · 线性部署和三个普通 Wasm 后端的调用边界

**W-C 的两种内存配置均通过双实例业务对照。L-I、L-C、L-Q 均通过 322 B 夹具及按 Wasm 类型解码的回调检查。** jit/wasm 直收两份 WasmGC 输入均在第一个数组类型处拒绝。另有一项宿主假设被否定，Wazevo/amd64 返回 `i32` 时，承载结果的 `uint64` 槽高 32 位可能保留原参数。按 `api.DecodeU32` 读取，低 32 位正确。

[逐组结果和证据路径](records/results.csv) · [首个差异](records/differences.csv) · [输入摘要](records/inputs.json) · [环境和源文件摘要](records/environment.json) · [实际命令与进程退出码](records/commands.jsonl)

## 复跑

在仓库根目录使用 Linux/amd64、Go 1.27.5、Python 3.12、支持 WasmGC 的 Node.js 和允许追踪子进程的 strace。首次下载依赖需要网络。本轮使用已有缓存及 `GOPROXY=off`。输出目录必须是不存在的绝对路径。只对仓库可信输入运行。

```sh
base=$(mktemp -d)
python3 -B experiments/wasmgc/smoke/run.py --out "$base/p16"
python3 -B experiments/wasmgc/smoke/summarize.py "$base/p16"
# 只读复核随仓库保存的 CSV
python3 -B experiments/wasmgc/smoke/summarize.py experiments/wasmgc/smoke/records
```

[入口](run.py)复用 [P15-I 的临时夹具生成](../interpreter/run.py)，按原样复制 P14 的 cases.py 到临时树执行，校验模型和各输入摘要。两套宿主通过 [Go module 锁定](go.mod) 和构建标签隔离。检查 `go mod verify`、`go mod tidy -diff`、gofmt、两组 vet 和 [Go 测试](smoke_test.go)。每个后端与任务各起新进程，30 秒外部截止。独立运行 [V8 对照](records/build/v8.log)。缺少验证能力时保留其他实验并报告不完整。

2026-12-27 UTC，研究起点为 `f5fe28dd`。本轮构建时仓库位于 `daf5f90f`，研究目录有尚未提交的源码。[官方构建](records/build/official-binary.log.gz)与 [QBE 构建](records/build/qbe-binary.log.gz)均为 `CGO_ENABLED=0 GOAMD64=v1`。前者的 [依赖图](records/build/official-deps.log)不含 jit/wasm，后者的 [依赖图](records/build/qbe-deps.log)不含 wazero。两者均未链接 `plugin`、`runtime/cgo`、`cmd/compile` 或 `cmd/link`。jit/qbe 使用自身的汇编和链接实现。28 个 [宿主追踪](records/trace/) 均只有初始 `execve`，未见新子进程。guest 运行环境仅有 `PATH=/nonexistent` 和 `GOMAXPROCS=4`。

[复算程序](summarize.py)逐条检查日志并校验两份 CSV。28 组中 19 组通过，6 个错误预期均检出，2 个 WasmGC 直送试验明确拒绝，1 个整槽比较失败。`DETECTED` 对应故意改错的预期，要求宿主非零退出并在指定比较处失败。`REJECT` 与 `RAW-SLOT-FAIL` 各自保留，不能并入相应输入的通过数。复跑脚本的退出码 0 表示矩阵执行完整且没有无法解释的偏差。

## W-C · 同源线性 Wasm

[原件](../../syscall/wasm/limit.wasm) 2,086 B，SHA-256 `d237829c15962b74120af91574acd11593d41507dd11e3f12b29fcd4cdecfe2d`。已核对 [P14 的八组存档](../../loader/next/artifacts/p14/linear.log)及[内存声明](records/history.json)。本轮只复跑官方 wazero compiler。原件无 `trap_access`，WasmGC 专属越界与槽清理不适用。

| Wazevo 配置 | 业务和实例 | 独立样例 `memory.grow(1)` 从 256 页开始 | 增长后的状态 |
| --- | --- | --- | --- |
| 默认 | [1,602 条通过](records/logs/W-C-business-limit.jsonl.gz) | [返回 256](records/logs/W-C-memory-memory.jsonl) | 257 页，可写第 16 MiB 后的第一个字节 |
| `WithMemoryLimitPages(256)` | [1,602 条通过](records/logs/W-C-business-limit-256.jsonl.gz) | [返回 −1](records/logs/W-C-memory-memory-256.jsonl) | 仍为 256 页，首尾字节保持，边界外写入失败 |

[业务驱动](linear.go)逐条核对 522 次 `reserve`、1,050 次 `used`、30 次 `work`。额度不足 147 次、参数错误 258 次均为普通返回。关闭前核对两侧全部 32 个单元。关闭左侧、清除宿主引用并 GC 后复用名称，验证新实例全零以及首次写入，右侧 32 个单元保持不变。

原件和 [54 B 测试模块](records/fixtures/memory.wasm)都从 1 页开始，未声明最大页数。后者在同一 runtime 的两个实例中分别先增长 255 页，再尝试多长 1 页，最后调用 `memory.grow(0)` 并重读哨兵字节。16 MiB 限制的对象是每个线性内存，进程内其他实例、Go 堆、编译工作区与代码映射另计。

## L · 固定夹具和实际执行路径

[322 B 原字节](../../shadow-stack/lowered.wasm)的 SHA-256 为 `bcb7ade29260de9b3b72438a9bf5c8bcd08faea76c901d8b4b9304ed1cbcccb9`。使用独立的 [ABI 清单](abi.json)，没有向夹具写入版本。下表统计每组第一个实例中的连续 514 次调用。峰值为非空强根槽数。trap 的第一列根数在 `Call` 返回错误、Go 的 `defer` 清槽之前读取。

| 后端 | 实际执行证据 | 正常返回 / 恢复 | `unreachable` | 峰值 | trap 时 → 清理后 |
| --- | --- | --- | ---: | ---: | ---: |
| L-I | [interpreter 调用栈](records/logs/L-I-probe-lowered.jsonl.gz) | 42 / 42 | 512 | 2 | 2 → 0 |
| L-C | [Wazevo 调用栈](records/logs/L-C-probe-lowered.jsonl.gz) | 42 / 42 | 512 | 2 | 2 → 0 |
| L-Q | [QBE 调用栈](records/logs/L-Q-probe-lowered.jsonl.gz) | 42 / 42 | 512 | 2 | 2 → 0 |

[官方 wazero v1.12.0](records/build/origin-github.com-tetratelabs-wazero.log)对应提交 `2ab480b55fa408d6b35df97fe32a60d08bd6e201`。[官方适配器](bridge/official.go)显式区分 interpreter 与 compiler。[分派检查](bridge/evidence.go)记录实际调用的导出对象类型，在回调中采样当前 goroutine。L-I 命中 `interpreter.(*callEngine).callGoFunc`，L-C 命中 [Wazevo 从原生入口回到 host 的分支](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L334-L462)。W-C 无导入，在独立的 [listener 诊断运行](records/logs/W-C-dispatch-limit.jsonl.gz)观察到 23 个函数，包括 start 23、`used` 21、`reserve` 22、`work` 20。正常业务进程关闭 listener，核对实际 `*wazevo.callEngine` 与 `Call` 结果。

[QBE 适配器](bridge/qbe.go)只接受编译组。消费方实际链接 [jit/wasm v0.6.0](records/build/origin-modernc.org-jit-wasm.log)、[jit/qbe v0.7.0](records/build/origin-modernc.org-jit-qbe.log) 和 [qbe v0.20.5](records/build/origin-modernc.org-qbe.log)。经公开 `WithGoModuleFunction` 和导出函数 `Call`，回调栈中可见 `CallABI0`、`jit1.e7`、`jit1.f7`、`jit3.f0`、`Yhostcall` 和 `Xhostcall`。[该版本的 Interpreter 配置](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/config.go#L59-70)同样返回 compiler。实验未生成 QBE IR、汇编或函数地址转换。

L-Q 另将 [442 B 原件](records/logs/L-Q-raw-original.jsonl)和 [472 B 派生件](records/logs/L-Q-raw-trap.jsonl)直接交给 `CompileModule`。两者均在偏移 11 的 `0x5e` 拒绝，错误为 `malformed module: offset 0xb: malformed function type`。[解码器](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/module/decode.go#L208-222)此处仅接受 `0x60`。未进入实例化或调用。这里能定位到 decode，其他未提供阶段信息的错误按实际 API 边界保留，不臆测编译器内部阶段。

## 槽、重入和错绑

[三组共用的实现](slots.go)沿用 [旧夹具语义](../../shadow-stack/heap.go)，0 表示 null，1 和 2 是局部槽，3 是表达式临时槽。每次 `Call` 用新帧，通过 context 传递并核对回调中的实际模块身份。[调用驱动](probe.go)先执行 `probe(4096,0)`，连续 512 次 `probe(5,1)`，再执行一次正常调用。按照 [V8 参考逻辑](../interpreter/reference.mjs)在 Go 和 Python 分别从 123 做每次 12,288 步的 i32 递推。两次 hash 为 1295462523 和 −1100062597。每次 trap 都无 phase，hash 不变。

- 实际 helper 内记录的正常顺序为 `new put new put link put next put put value next value put`。phase 1 到 6 分别出现在第 6、6、9、9、13、13 次操作之后。trap 只执行前五次。整段共 2,598 次回调。
- 正常路径各 phase 强制 GC。每组主试验及额外实例检查共 7 条正常路径，强根槽数均为 `1 1 1 1 0 0`，弱引用有效数均为 `2 2 2 2 0 0`。前四次还核对了对象环和身份。单次 GC 后失效为本轮观察，不能推导回收期限或 RSS 变化。
- 主序列后，在一侧 phase 1 内嵌套调用另一实例，先 trap 再恢复，核对外层环、槽与 hash。关闭左侧后复用名称和 compiled module，检查新旧两侧不同的状态。以上共 6 条额外调用，主序列统计不含这部分。

[绑定验证](bindings.go)对照 `ImportedFunctions`、清单、宿主的操作用途和签名，编译 host 后复核导出。每组缺字段、错模块、错名称、错参数、错结果、ABI 版本不符、同签名互换共 7 个预检反例全部拒绝，回调增量为 0。前五类另用隔离 runtime 绕过预检，实际链接均拒绝且无回调。版本来自外部清单，只由预检判断。

[三组绑定原始记录](records/logs/)中，`swap-control` 在隔离 runtime 真实互换 `heap.value` 和 `heap.next`。同签名允许链接，调用在第七次操作出现首次差异。偏移 `0x102` 的 `call` 实际执行 `value`，下一个 `put` 拒绝槽 17。三个 `Call` 均将 host panic 返回成 error，强根槽从 1 降到 0。正常实例在每轮反例后仍可调用。同一 runtime 复用一次注册的 `env` 和 `heap`，再次分别编译并以原名注册会返回名称冲突。这里记录的是公开 `Compile` 调用，实际代码发布次数和驻留成本另测。

## i32 和 i64 的独立检验

[87 B 样例](fixtures.py)的输入为 `(i32,i64)`，结果为 `(i64,i32)`。guest 在调用前后分别对两种宽度做不同的运算。[宿主回调](roundtrip.go)核对参数，执行两次 GC，在两次 GC 之间从外层实例重入另一实例，再检查外层参数、根、context 和返回值。[L-I](records/logs/L-I-roundtrip-exchange.jsonl)、[L-C](records/logs/L-C-roundtrip-exchange.jsonl)、[L-Q](records/logs/L-Q-roundtrip-exchange.jsonl)均通过。故意把内部调用预期 `0x8a7850dc` 的最低位改为 1 时，三组都在第一次返回检出。

**保留整槽比较失败。** [首次试跑](records/first/L-C-roundtrip.jsonl)直接比较 `uint64` 槽，L-C 内层结果 `0xf7a0811c8a7850dc`，预期 `0x8a7850dc`。[严格复现](records/logs/L-C-strict-exchange.jsonl)仍失败。独立的 [39 B `i32.wrap_i64`](records/logs/L-C-wrap-wrap.jsonl)移除了回调、GC、重入和多返回，固定低位并改变参数高位。L-C 返回槽的高位依次为 `0`、`0xf7a0811c`、`0x31415926`，L-I 与 L-Q 均为 0。

[Wazevo Call](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L181-L190)复用参数和结果缓冲区，[amd64 写回逻辑](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_entry_preamble.go#L232-L238)只写 `i32` 的四字节。按 [公开 API](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/api/wasm.go#L715-L733)解码后只比较 Wasm 指定的位宽。适配器不能依赖整个槽清零。

本项只验证这组普通 Wasm 输入和调用契约。P18 的新绑定需独立复验。322 B 夹具不参加业务排名。长期驻留、长循环调度和新对象模型另列。darwin/arm64 未测。
