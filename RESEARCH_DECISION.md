# wasm-go-jit 研究结论与架构决策

**P0–P23 到此结题，暂停推进 wazero 的第三个 GoEngine。** 在 Go 宿主中直接运行可信 MoonBit WasmGC 时，优先用 go-quickjs 的 `wasm` 包做集成验证。允许从源码重编时，保留 wazero 的线性 Wasm 方案。冻结进程内 Go Compiler 与动态 Loader 的开发，保留原型、失败记录和复现方法。

证据截至 2026-12-27 UTC，基于 [P23 快照 `b805c6412aa5`][snapshot]。本决定经评审批准、合入 `main` 后生效。范围仅限本仓库的研究与选型，不代表 GoEngine 已通过发布或上游集成验收。

## 为什么可以结题

[最初的设想][goal]是让已启动的 Go 进程把 Wasm 编译成原生函数，由 Go 调度执行并回收对象。实验分别检验了这条路径的可行性，以及运行 WasmGC 对 Go 编译器的依赖程度。

### 原生 Go 帧可行，安全卸载仍是阻碍

[P0–P7][loader] 在 Linux/amd64、Go 1.27.5 下将 `cmd/compile` 纳入宿主构建。三个固定样例 A/B/C 在 `CGO_ENABLED=0` 下完成进程内编译、重定位、注册和执行，运行时无需 Go plugin 或外部编译、链接进程。[P7 验证批][p7]中，宿主已初始化、模块未命中缓存时，每个样例各测 40 次。三个样例的就绪时间中位数在内存路径为 5.7–5.9 ms，在插件路径为 240–242 ms。就绪包含编译、链接和注册，不能当作单独的编译耗时。

[P8][p8] 在无调用、无轮询的动态循环中同时观测到异步抢占、GC 完成和对象保活。默认模式的首轮和复跑各有 5/5 个有效窗口。这是原生 Go 帧值得保留的独立研究成果。

**[P6 安全卸载仍未通过][gate]。** 新入口可以发布，旧调用也能继续执行，但已注册代码的内存映射保留到进程退出。128 个槽和 1 MiB 只限制样例的代码和数据映射，达到上限后拒绝加载。[P13][p13] 的批量注册缩短了 PC 查询时间，仍未解决历史版本累积。固定前端、私有 ABI、版本绑定和运行时注册同步也限制了推广范围。

### 复用 Go GC 可以独立于运行期 Go 编译

[P15–P21][paths] 和 [P22][roots] 验证了另一种分工。引擎负责 Wasm 校验、编译、调用和机器码生命周期。以 go-quickjs 为例，数值与引用分开存放。Go GC 扫描类型化引用槽并沿引用遍历对象图。JIT 在需要写屏障时通过 Go 代码更新指针。数值栈上的整数或地址本身不能保活 Go 对象。

因此，**已测 WasmGC 工作负载可以复用 Go GC，无需在运行期调用 `cmd/compile`。** 这些程序可以在引擎自行管理 guest 帧的条件下运行。独立 JIT 仍须自行处理轮询、回调、陷阱和代码回收，不能据此推断它具有 P8 的无轮询抢占能力。

## 依据工作负载选择

| 使用条件 | 决定 | 依据与代价 |
|---|---|---|
| 直接接收 WasmGC | 优先评估 go-quickjs 的解释模式 J-I 和编译模式 J-C | 短任务按首次结果选，长驻实例按复用成本选。J-C 允许混合执行 |
| 可以重编 MoonBit 源码 | 保留线性 Wasm 加 Wazevo（W-C） | [P23][timing] 对六个 smoke 程序和一份规则程序测了实例复用耗时。W-C 在五项领先，J-C 在一项领先，一项未定。此次对照同时改变了目标格式和引擎 |
| 必须沿用 wazero 且输入属于已支持子集 | 保留现有 lowering，将 WasmGC 转为普通 Wasm 交给 Wazevo（L-C） | 六个含 GC 类型的上游模块因 packed field 被转换前端拒绝，规则程序因 subtyping 被拒绝，均未进入 Wazevo |
| 评估 QBE 作为后端 | 跟踪 modernc/QBE，暂停扩展共用 lowering 的 QBE 路径（L-Q） | [P21][qbe] 中，同一程序的 14 组完整负载均由 L-C 领先，L-Q 在部分热操作上较快。已注册代码的驻留仍需计入成本 |
| 要求 Go 原生动态帧 | 保留 Go Compiler 加 Loader（G）作为研究对照 | 已覆盖受控样例。没有同口径的真实模块数据可证明它优于现有后端 |

## 从 442 B 样例到真实程序

[P22][fusion] 在 442 B 额度模块上把一次成功的 `reserve + used` 从 24 次 helper 调用降到 6 次。[P23 静态检查][scan]发现，七个上游原件均不满足该融合规则的类型前提。保留这个局部优化的实验结果，停止据此扩展 lowering 或修改 Wazevo。

[P23][p23] 在同一台 Linux/amd64 主机上采集两批数据，第二批从源码重建。使用 Go 1.27.5、`CGO_ENABLED=0`、[go-quickjs `2bbdfa8fe13f`][j] 与 [wazero v1.12.0][w]。输入受信任，跨宿主接口使用数值。

- 两批中，J-I、J-C 均完成七个原规模程序和对应的 smoke 版本。其中六个含 GC 类型且通过上游断言，`loop` 仅验证执行完成。另一份 67,128 B 的合成 JSON 规则程序在两种模式下均通过 18/18 份输入。
- J-C 在 JSON 诊断中的 18 次 `evaluate` 均进入原生代码，但 `start` 函数 181 因 `no general register to spill` 转入解释执行。结果正确不能证明所有函数均已原生编译。
- [开启取消检查后][cancel]，两批结果一致。对 J-I 和 J-C，每批各测五次。调用前已取消的 JSON 短求值全部执行完毕，执行中收到取消请求的长求值全部中断。若禁止已取消任务进入 guest，须另验宿主入口、竞态与外部副作用。

同一 WasmGC 规则程序每批处理 18 份文档。下表为[四轮配对测量][json]各轮中位数的范围，主计时关闭取消检查。

| 每批耗时 | J-I | J-C |
|---|---:|---:|
| 首次结果，含编译和实例化，不含进程启动 | 4.45–4.78 ms | 5.59–6.07 ms |
| 同一实例随后四批的平均耗时 | 2.14–2.21 ms | 1.18–1.23 ms |

这些结果支持按调用方式选型。实验未验证对不受信输入的隔离、跨平台一致性或进程总内存硬上限。[宿主往返非空具名 GC 引用][limits]也有已知限制。需要这些能力或禁止解释回退的应用，不能直接沿用上述结论。

## 何时重新立项

| 触发条件 | 届时要验证的问题 |
|---|---|
| Go 官方接受 [runtime/jit 提案][jit] 或提供可用的等价实验 | 用同一段含活引用和宿主回调的代码，对比注册帧与现有引用槽方案，检查栈增长、GC、调用成本和卸载条件 |
| 实际应用明确要求原生 Go 帧或无轮询抢占，且现有方案无法满足 | 用可复现的应用输入重新评估 G，保留 P8 的对照并要求真实前端、版本适配和驻留预算通过 |
| wazero 上游明确推进 [WasmGC][gc] 并提出可验证的集成需求 | 先按上游接口验证引用管理与调用边界，再决定是否需要改动 Wazevo |

截至 2026-12-27，[`runtime/jit` 的实现变更][cl]仍待评审，尚未合入 Go 主线。Go 1.28rc1 的 [cgo.Open][cgo] 实验加载的是 C 共享库，无法替代 Go 对象文件加载或 JIT 帧注册。在出现上述新证据前，不启动 P24。

## 复核入口

在[证据快照][snapshot]根目录运行下列命令，可离线核对保存的记录。完整重跑见 [Loader 复现说明][repro]、[WasmGC 实验索引][paths] 和 [P23 复现说明][p23run]。

```sh
make loader-check
make loader-next-check
cd experiments/wasmgc/p23
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py records
python3 -B verify.py replica
python3 -B compare.py
```

[snapshot]: https://github.com/xowenx/wasm-go-jit/tree/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e
[goal]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/README.zh-CN.md?plain=1#L5-L9
[loader]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/loader/REPORT.md?plain=1#L5-L20
[p7]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/loader/artifacts/p7/validation/samples.csv
[p8]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/loader/next/README.md?plain=1#L28-L47
[gate]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/loader/README.md?plain=1#L123-L133
[p13]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/loader/next/README.md?plain=1#L135-L163
[paths]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/REPORT.md
[roots]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p22/REPORT.md?plain=1#L104-L165
[timing]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p23/directions.csv
[qbe]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/REPORT.md?plain=1#L40-L46
[fusion]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p22/REPORT.md?plain=1#L33-L58
[scan]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p23/records/scan.json
[p23]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p23/REPORT.md
[j]: https://github.com/go-quickjs/go-quickjs/tree/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm
[w]: https://github.com/wazero/wazero/tree/2ab480b55fa408d6b35df97fe32a60d08bd6e201
[cancel]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p23/REPORT.md?plain=1#L84-L89
[json]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p23/REPORT.md?plain=1#L42-L68
[limits]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p22/REPORT.md?plain=1#L268-L274
[jit]: https://github.com/golang/go/issues/78189
[gc]: https://github.com/wazero/wazero/issues/1860
[cl]: https://go-review.googlesource.com/c/go/+/826384
[cgo]: https://github.com/golang/go/blob/go1.28rc1/src/runtime/cgo/library.go#L15-L46
[repro]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/loader/next/REPRODUCE.md
[p23run]: https://github.com/xowenx/wasm-go-jit/blob/b805c6412aa5bb2fc853a6e4145fcc3374c37ba271ad3dbcc1e892dcb3d7f85e/experiments/wasmgc/p23/README.md
