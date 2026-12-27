# WasmGC 需要把 Go 编译器嵌入宿主吗？

**运行 WasmGC 可以独立于动态 Go 代码加载。** 本轮用 Go 构建一次宿主，运行时由指定的解释器直接处理 MoonBit 生成的 WasmGC 字节。两个模块各通过 1,602 次调用。环形引用试验还暴露了一个解码缺口和一处 trap 后的延迟清理。建议先验证复用现有 Wasm 后端的成本，把原生 Go 栈作为独立研究方向。

[复跑与原始输出](interpreter/README.md) · [Agent 任务书](AGENT_PROMPT.md) · [P8–P14 证据](../loader/next/README.md) · [早期 shadow stack](../shadow-stack/README.md)

## 把三个问题分开

1. **WasmGC 要求什么？** 模块能观察到类型、引用身份、别名、可空性、字段读写和 trap 等语义。[Core 规范的 Store](https://github.com/WebAssembly/spec/blob/7296ef2a49f97948933a429d754ef3beb4a132ac/document/core/exec/runtime.rst#L82-L109) 把不可观察的回收策略留给实现。可使用宿主 GC，也可单独维护 guest heap。若有环，单纯引用计数还需另行处理环。
2. **Go GC 怎样看见对象？** 对象之间用 Go 指针连接，活的 guest 引用必须经 Go 能扫描的根保活。Go GC 不会追踪普通整数中的地址。解释器可用带类型的槽或根表，JIT 可用显式根帧，引用写入可通过普通 Go helper 获得写屏障。生命周期、异常清理和调度仍由引擎负责。
3. **为什么还研究 Go 编译器？** 若目标包括真实 Go 栈帧、Go ABI、栈图、逃逸分析和 Go 自身的抢占路径，复用工具链有独立价值。它也带来版本绑定、代码注册、常驻元数据和发布同步问题。[P8–P13](../loader/next/README.md) 测到的局部收益不能推导出真实 MoonBit 模块的端到端收益。

这里的“无 Go 编译器”限定在 **宿主执行 guest 时不调用或内嵌 `cmd/compile`**。构建 Go 宿主仍使用 `go build`。解释器的 `CompileModule` 可以校验和准备内部指令。换用已有 Wasm JIT 后，同样可在运行时生成机器码。

| 路线 | 参考与现状 | 仍需承担的工作 |
| --- | --- | --- |
| I · Go 解释器与 Go 堆 | [P15-I 已运行](interpreter/README.md)。[该 fork 的 struct 和 array](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/wasm/gc_heap.go#L5-L85) 使用 Go 对象和 `[]any` | 维护活根、处理 trap 和类型系统，测解释分派成本 |
| L · WasmGC 降级为普通 Wasm 与 Go helper | [早期实现](../shadow-stack/lower.py) 只支持某个二节点样例。下一步让同一份降级产物交给 wazero interpreter 和 Wazevo | 有类型的前端、引用槽、索引重写、helper 调用次数以及清理路径 |
| J · 直接支持 WasmGC 的 JIT | [go-quickjs 引用槽和写屏障](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs.go#L10-L19) 与 [GC helper](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_gc.go#L14-L35) 提供现成对照，P14 已实测 | 机器码的根发布、屏障、抢占与平台支持。优先复用现有实现 |
| G · 生成原生 Go 帧 | [P7](../loader/REPORT.md) 验证了 A/B/C 的进程内编译加载。[P14](../loader/next/artifacts/p14/frontend.log) 中现有前端拒绝真实模块 | 同一语义前端、版本专用的编译加载、注册预算、并发安全 |
| 独立 guest heap 或现成外部引擎 | 自建 tracing collector 可让 guest 使用独立对象图。V8 可作跨实现语义对照 | 宿主跨堆持有、循环、回收时机和资源上限。V8 对照不构成纯 Go 部署证据 |

**建议先做 I 与 L 的对照。** I 直接消费原件。L 在有类型的前端验证后，保留普通 Wasm 的整数、控制流与内存操作，仅把引用操作改写为槽操作和 host calls，复用现有后端。L-I 与 L-C 分别显式选择解释器和 Wazevo，使用同一份降级产物。这样能分别回答“这段代码需要 JIT 吗”和“为引用操作跨边界付出了多少”。[该 GC fork 的优化编译器](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/engine/wazevo/engine.go#L145-L156) 会拒绝含 struct 或 array 的原始模块。L-C 通过也不能宣称 Wazevo 已原生实现 WasmGC。

## P15–P21 实验和验收

以下为研究顺序。只有 P15-I 的结果已计入本轮。每项分别记录已通过、明确拒绝、失败或未测，保留最小复现。

| 编号 | 要回答的问题 | 交付与验收 |
| --- | --- | --- |
| P15-I | 不在运行时使用 Go 编译器，能否直接执行真实输入？ | 已交付[可执行基线](interpreter/)。包括按实例观测、活环与无根环、异常路径和进程追踪。隐式递归类型仍被此版本拒绝 |
| P16 | 跨引擎比较时哪些状态属于实例？ | 固定输入、调用、trap 分类和快照格式。区分 runtime、compiled module、instance 与 call。两个实例共享只读代码，状态、预算和根帧分别持有。测试 start 期间调用、初始化失败、关闭重建和跨实例误用 |
| P17 | 能否从真实二进制得到有类型的模块？ | 复用合适的解码校验器，输出带原始偏移的类型、索引和控制栈。覆盖 P14 两个模块与 nodes 的两种编码。用自引用、非法前向引用、截断、错误段序和分支类型不匹配区分合法与非法输入 |
| P18 | 能否让现有后端继续处理整数和控制流？ | 保留类型化 loop、block 参数、分支栈、i32 环绕和 start。重写导入造成的函数索引变化，覆盖 call、export、start 等实际位置。生成普通 Wasm 后再校验。先以独立的数值样例运行两后端，完整 P14 需等 P19 |
| P19 | Go GC 能否在无动态 Go 栈图时精确保活并释放？ | Go 堆上构造 struct、array 及真实指针边。Wasm 只持有受检的槽编号，0 代表 null。对 locals、操作数、globals、跨调用临时根和失败清理写出所有权规则。用循环、别名、失效槽和强制 GC 验证 |
| P20 | 两种执行路径的可观察行为是否相同？ | 从原始输入开始，L-I、L-C 与独立模型、V8 交叉比对。逐条报告首个差异、状态、trap 类别、源偏移与后续可用性。原始 nodes 编码在 I 上的拒绝保留为兼容性差异 |
| P21 | 何时值得启用编译或原生 Go 帧？ | 语义通过后再做分段和端到端计时。对照 I、L-I、L-C 与可复现的 J。G 仅在同一前端与同一输入通过后加入。交付原始 CSV、分析脚本、环境与建议，支持保留解释器的结论 |

### P16–P19 的易错点

- 基于 [442 B 和 472 B 原件及摘要](../loader/next/artifacts/p14/inputs.sha256)。原始模块类型段有 7 个条目，规范化 WAT 不能还原所有索引与控制流编码。处理 `data_count` 在 code 前的合法次序、空段、custom section、LEB 边界及索引越界。按二进制校验，不能按摘要、长度或导出名派发业务实现。
- 先列出实际类型和操作码覆盖表。P14 的 start 创建 32 个 i32 元素的数组并放入结构体，由可变全局引用持有。`work` 是整数循环，跑通它不能验证别名和引用写入。`nodes` 在同一调用中改写引用并构造环，补足这个空白。
- helper 必须能在 start 执行期间找到正确的实例。根表不能按一个全局的“当前实例”路由。若槽可复用，给出防过期和跨实例访问的机制。guest 可见的普通内存不能任意伪造或覆盖私有引用。对超出已验证子集的输入显式拒绝。
- 逐个标注临时根的最后使用点。保存返回引用后再释放被调用者的根。无论正常返回、trap、取消或初始化失败均清理对应帧，同时保留仍可达的 globals。不能只在实例关闭时清一张永久持有所有对象的表。
- 通过弱引用对照存活、脱根和回收。区分根表条目数、可达对象、Go heap 和 RSS。分别验证长循环中的调度与取消，host callback 中触发 GC 不能作为机器码循环内发生抢占的证明。

### P20–P21 的对照口径

- 每个输入用两个独立实例重放 [P14 生成器](../loader/next/p14/cases.py) 的 1,602 条调用。147 次额度不足与 258 次参数错误是普通返回。另在派生模块用 32 和 −1 验证两次 bounds trap，检查后续读写、关闭重建和另一实例的 32 个槽。
- 两种 nodes 编码均保留，核对六个 phase、返回 42、hash 和 trap 后恢复。再做 512 次连续 trap，报告逐次根数、峰值、是否在下一次分配或正常调用前释放，以及结束后的弱引用状态。L 应在每次失败出栈后回到调用前的根基线。增加改变常数、数组边界或类型编号的合法变体，按变体语义重算期望值。
- 固定后端版本，可从 [P14 使用的 wazero](https://github.com/wazero/wazero/tree/2ab480b55fa408d6b35df97fe32a60d08bd6e201) 起步。两个模式记录实际执行路径和相同产物的摘要，禁止静默切换。不要混用不同 fork 的依赖图。将宿主构建、guest 解码校验、lowering、后端准备、实例化与 start、首次调用、热调用和缓存命中分开。
- 复用 [14 个负载点和 30 轮交错次序](../loader/next/p14/series.py#L24-L39)。一次短操作为一对 reserve 和 used，一次计算为 `work(4096, seed)`。每个候选对照都报告配对差、胜次、先后次序、p50/p95 和真实执行计数。另测引用分配密集和连续 trap。分别记录 helper 次数、分配量、残留根和常驻内存。不要把 `work` 的速度直接外推到引用密集程序。
- 推荐依据是目标负载的端到端耗时、内存和部署限制。若 L-C 只在长整数循环获益，保留 I 并写出适用条件。若瓶颈在跨边界调用，再对照 J 的直接实现。若目标明确要求 Go 原生帧，再投入 G。性能胜出不抵消错误语义或无法界定的根增长。

## 原生 Go 栈支线

保留 **P15-G** 的编译器复用与加载整合、**P16-G** 的进程级注册与预算实验，独立于 L 进行。把 P9 异常结算、P10 宿主、P12 优化开关与 P13 批量注册放入同一固定版本构建，复跑 A/B/C 和 P8 活引用对照。多 Engine 共享进程时，按原始字节、features、ABI、工具链与构建选项区分产物，实测额度、重复发布、失败与并发读取。未证明安全卸载前按常驻计算。G 复用 P17 的有类型表示后，才可参加同一组 P20 和 P21。上面的 P15-I 结果无法替代这些证据。
