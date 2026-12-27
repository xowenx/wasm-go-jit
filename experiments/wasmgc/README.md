# P15–P21 · WasmGC 引用管理与执行后端的对照实验

**先用现有的 322 B 普通 Wasm 模块接通三个后端，再实现共享的 WasmGC lowering。** 本轮要回答两个问题。Go 显式保存引用时，能否正确管理对象和失败路径？在同一份降级产物上，Wazevo 或 QBE 的执行收益能否覆盖首次编译、跨边界调用与代码常驻成本？

[可直接交给 agent 的任务书](AGENT_PROMPT.md) · [P15-I 复跑与输出](interpreter/README.md) · [P14 真实输入](../loader/next/README.md) · [原生 Go 加载实验](../loader/REPORT.md)

截至 2026-12-27 UTC，P15-I 已运行。P16–P21 是后续计划。下文关于 modernc 的判断来自固定版本源码，尚未在本仓库运行 L-Q。

## 对照组与证据边界

| 组别 | 引擎实际接收的输入 | 作用 |
| --- | --- | --- |
| I | 原始 WasmGC → [P15-I 解释器](interpreter/go.mod) | 直接消费 WasmGC 的功能和端到端成本基线 |
| L-I | 普通 Wasm → wazero interpreter | 在降级路径中保留解释执行 |
| L-C | 与 L-I 逐字节相同 → Wazevo | 与 L-I 比较同一 wazero 版本下的执行模式 |
| L-Q | 与 L-I 逐字节相同 → `modernc.org/jit/wasm` → QBE | 与 L-C 比较两套现成 runtime 的编译、调度及代码驻留 |
| G | 原始 WasmGC → Go 编译器 IR → `cmd/compile` → 内存加载 | 独立研究动态 Go 帧直接持有指针、逃逸分析与无轮询抢占 |

三个 L 组共用一份前端、helper ABI、Go 对象实现和用例。这里的 helper ABI 指 Wasm 导入及其绑定契约，Go 的 ABI0 与 ABIInternal 由各后端处理。JIT 只处理数值和受检句柄。Go 端用有类型的根槽与指针字段保活对象，由普通 Go 赋值触发所需写屏障。`go build` 构建宿主，I 和 L 运行 guest 时不内嵌或调用 `cmd/compile`，不用 CGO、Go plugin 或外部编译链接进程。

[Wasm 规范](https://github.com/WebAssembly/spec/blob/7296ef2a49f97948933a429d754ef3beb4a132ac/document/core/exec/runtime.rst#L82-L109) 允许实现自行选择回收策略。L 的成功标准是引用语义、可达性和异常清理。它无法替代 [P3](../loader/REPORT.md) 的动态栈帧唯一强根或 [P8](../loader/next/README.md) 的无轮询抢占证据。I 与 L-I 的差值还包含引擎版本、对象表示等因素。L-C 与 L-Q 的差值也包含 runtime 和 host bridge 的成本。单独测量 lowering 和 helper 调用，避免将总差值归给单个环节。

### 为什么先接现成的 QBE runtime

| 一手证据 | 对实验的影响 |
| --- | --- |
| [jit/wasm 解码器](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/module/decode.go#L208-222) 只接受 `0x60` 函数类型。两份 P14 模块的首个类型是 `0x5e` 数组 | 原件直送作为诊断对照。L-Q 跑普通 Wasm，单独记录原件的拒绝。暂不写 QBE IR 生成器 |
| [jit/qbe 的 ABI0 契约](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/api.go#L132-166) 限制普通参数和结果中的 Go 指针。[底层 loader](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/internal/loader/stackmap.go#L14-25) 可以接收显式位图，[默认前端](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/internal/frontend/frontend.go#L141-159) 为 TLS 提供参数位图 | `NO_LOCAL_POINTERS` 描述默认局部槽。把对象指针留在 Go 端，避免依赖后端自动推导 guest 指针活跃区间 |
| [注册代码标记为汇编](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/RUNTIME_CONTRACT.md#L178-208)，jit/wasm 在循环里插入 poll | 测量计算循环中的 GC、调度和取消，保留 poll 配置。进入 goroutine 栈不能单独证明异步抢占 |
| [链接与卸载约束](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/DESIGN.md#L157-210) 和 [jit/wasm 的代码保留说明](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/README.md#L147-171) 明确已注册代码常驻进程 | 分开核算实例对象、编译工作区、机器码和注册元数据。`Close`、`Trim`、缓存淘汰均不能作为已卸载的证据 |

## P15-I · 保留现有基线

[已有结果](interpreter/README.md) 覆盖两个 MoonBit 输入各 1,602 次双实例调用、两次 bounds trap 和关闭重建。该版本拒绝 `nodes.wasm` 的隐式单成员递归。显式 rec 版本的连续 512 次 trap 中，第 511 次根表有 1,022 项，第 512 次降至 2 项，随后一次正常返回后为 0。这是延迟保留的观察。根数无法给出字节上限。保留拒绝与延迟清理记录，新实现独立记分。

## P16 · 先隔离后端与生命周期问题

**第一份交付物是三后端冒烟结果和可复跑驱动。此时无需实现 WasmGC 前端。**

1. 首轮固定 Linux/amd64、Go 1.27.5、`CGO_ENABLED=0`。L-I 和 L-C 使用 [P14 的上游 wazero 2ab480b](https://github.com/wazero/wazero/tree/2ab480b55fa408d6b35df97fe32a60d08bd6e201)，显式选择 interpreter 或 compiler。旧 [shadow-stack/go.mod](../shadow-stack/go.mod) 引用了另一个 fork，只复用样例和语义。L-Q 锁定 [jit/wasm v0.6.0](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/go.mod)、`modernc.org/jit/qbe v0.7.0` 和 `modernc.org/qbe v0.20.5`，记录实际依赖图。各引擎用隔离构建入口，I 保持原有依赖。以消费方模块解析的版本为准，不依赖上游开发目录中的本地 replace。
2. 三组直接读取 [lowered.wasm](../shadow-stack/lowered.wasm)，322 B，SHA-256 为 `bcb7ade29260de9b3b72438a9bf5c8bcd08faea76c901d8b4b9304ed1cbcccb9`。按 [导入签名](../shadow-stack/lowered.wat) 绑定 `env.phase` 和 `heap.{new,link,value,next,put}`。共用 [Go 对象和槽语义](../shadow-stack/heap.go)，重置每次调用的帧与计数。该夹具的固定槽布局只用于冒烟。
3. 对照 [V8 驱动](interpreter/reference.mjs)。同一实例从 hash 123 开始，`probe(4096,0)` 返回 42，依次观察 phase 1–6，hash 为 1295462523。连续 512 次 `probe(5,1)` 必须触发 `unreachable`，不进入 phase，hash 不变，每次返回宿主后调用帧无残留根。再次正常调用，返回 42，按有符号 i32 读到 −1100062597。用独立递推计算期望值，保留一次故意错误的反例。
4. 用构建信息、显式配置和可检查的执行证据确认引擎。[jit/wasm 的 Interpreter 配置也会返回 compiler](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/config.go#L59-70)。记录 API 路径、实际执行的后端、输入摘要、失败阶段与原始错误。另将两个 P14 原件直接交给 L-Q 的底层 runtime 做拒绝对照，不允许失败后静默切换到 I。
5. 分清 runtime、已编译模块、实例、调用帧。共享只读代码，两实例交错执行，关闭一个并重建，核对另一实例的 hash 与根。测 host 注册一次再复用和重复注册两种情况。[该版本创建 host module 也调用编译器](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/host.go#L273-321)。避免为每个实例重新编译同一套 helper。

若某后端失败，保留最小复现、版本及拒绝阶段。继续验证其他候选，失败组合不参与性能排名。P16 通过只说明普通 Wasm 与 host ABI 能配合运行。交付时用一行对应一个输入和后端，列出版本、摘要、模式、执行结果、trap、峰值根数、退出后根数及证据路径。

### P16 的调用边界检查

此项只验证 Wasm 导入与 Go host API 之间的约定。L-Q 用 [jit/wasm 的公开接口](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/host.go#L33-47) 注册有明确签名的 Go 回调，通过导出函数的 `Call` 进入 guest。由 runtime 负责 [Yhostcall → Xhostcall](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/rt/abi0_linux_amd64.s#L130-143) 和 [入口地址与栈界限](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/rt/abi0.go#L38-56)。禁止将原生 PC 强转为 Go `func`，或用 Go 函数值地址代替 ABI0 入口。[genabi0](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/cmd/genabi0/README.md#L13-24) 收集已有汇编入口的地址，不能推导签名、栈界限或生成任意函数适配器。

| 检查 | 验收证据 |
| --- | --- |
| 导入绑定 | 对照 [6 个导入](../shadow-stack/lowered.wat#L2-L11)，记录模块名、字段名、参数与结果序列、helper 用途和 ABI 版本。旧夹具没有版本字段，用随附清单与宿主配置对照，保持 Wasm 字节不变。检查缺失导入、同名参数或结果类型错误、版本不匹配。上述三类错误必须在 guest 的 start 或首次调用前拒绝，回调次数为 0，原有实例仍可用 |
| 同签名错绑 | `heap.new` 与 `heap.put` 都是 `(i32,i32) → i32`，`heap.next` 与 `heap.value` 都是 `i32 → i32`。在独立测试中交换一对有相同 Wasm 签名的 helper，要求绑定检查或行为对照检出。由实际执行的 helper 记录操作，不能仅在导入名一侧打点 |
| 双向调用 | 正常路径核对下列顺序、phase、返回值与 hash。再用独立样例验证 Go → guest → Go 的参数与返回值，覆盖非对称的 i32/i64 位模式和回调中强制 GC 后的结果。用另一实例做嵌套调用，检查外层实例与帧未串用。保留不可用模式的明确拒绝 |

对固定的 [322 B 夹具](../shadow-stack/lowered.wat#L55-L151)，正常路径的 13 次 `heap` 调用依次为 `new put new put link put next put put value next value put`，另有 6 次 `env.phase`。`probe(5,1)` 在前 5 次 `heap` 调用后触发 trap。记录出错时和宿主清理后的根数，验收看后者。调用轨迹只用于该夹具的功能对照，P18 生成的新产物可以采用不同的 helper 划分。计时关闭轨迹探针。

## P17–P19 · 实现一份共享的 lowering 和 Go 对象层

### P17 · 从原始字节建立类型与控制流

输入包括 [original.wasm](../loader/next/artifacts/p14/original.wasm)（442 B）、[trap.wasm](../loader/next/artifacts/p14/trap.wasm)（472 B）、[nodes.wasm](../shadow-stack/nodes.wasm)（247 B）及 [P15 生成的显式 rec 变体](interpreter/run.py)（249 B）。保留原始摘要、类型索引、指令偏移、栈类型和分支签名。优先复用可验证的解析器，列明版本、许可证和覆盖缺口。

- 直接解码原始二进制。P14 有 7 个类型条目，规范化 WAT 会改变布局。覆盖合法空段、custom 段、`data_count` 在 code 之前、LEB 边界、带参数的 loop 以及[两种合法的单成员递归编码](https://github.com/WebAssembly/spec/blob/7296ef2a49f97948933a429d754ef3beb4a132ac/document/core/binary/types.rst#L127-L133)。
- 给出已支持的类型、指令和导入表。用截断、非法前向引用、错误段序、索引越界与分支类型不匹配验证拒绝路径。区分格式错误、验证失败、合法但未支持三类输入。在调用后端或发布状态之前拒绝。

### P18 · 保持普通 Wasm 的执行语义

保留数值运算、i32 环绕、普通内存和结构化控制流。将已验证的引用操作改写为受控的 helper 调用，维护类型和函数索引映射，检查新增导入对 call、export、start 等位置的影响。隔离内部导入命名空间，拒绝与私有 helper 冲突的输入。输出版本化的 helper 清单、源偏移映射、普通 Wasm 字节和摘要，重新验证输出。将 helper ABI 版本与绑定清单摘要纳入适配层的缓存键，分别改变版本和清单内容，验证两种情况下旧绑定都不被复用。先用独立数值与分支样例验证各后端。

**语义试验**每个源输入只生成一份产物，分发给三个 L 组并核对哈希。**端到端计时**让每组从相同原件独立执行相同的 lowering，检查输出摘要一致。不能提前为某一组免除前端成本。

### P19 · 明确谁持有每个引用

- 槽 0 表示 null。Go 堆保存 struct、array 和对象间指针。locals、操作数、跨调用参数与返回值、globals 分别定义根的建立、转移与释放规则。相等性按对象身份判断，两个槽可指向同一对象。先保住返回引用再释放 callee 帧，验证覆盖写、别名、嵌套调用、临时根最后使用点和环。
- 在 start 首次调用 helper 时即可定位实例，支持重入，隔离不同实例和调用。检验空槽、越界、过期槽、跨实例访问和名称复用。禁止把 Go 指针编码成整数交给 guest，禁止从 guest 可写内存伪造私有引用，禁止用全局“当前实例”路由。
- 正常返回、trap、取消和 start 失败都释放对应临时根。trap 前已提交的可见写入遵循 Wasm 语义。失败初始化清理未发布的实例状态。取消若按 runtime 契约关闭实例，单列关闭行为和重建验证。
- 用 `weak.Pointer`、活跃对照和主动漏清一槽的负对照验证探针。以 phase 1–4 检查环的存活，phase 5–6 观测局部根已清空后的可达性。记录调用帧的即时根数与后续弱引用变化。弱引用在观察窗内未失效记为回收未证实。不要用固定 GC 次数推导泄漏，也不要以 RSS 下降代替根检查。

## P20 · 语义、异常和调度分别验收

| 项目 | 可核对的通过条件 |
| --- | --- |
| MoonBit 原件与派生件 | 每个 L 组对每个输入从原始字节开始，双实例交错执行 [1,602 条调用](../loader/next/p14/cases.py)。逐条核对模型，147 次额度不足与 258 次参数错误分别返回 −1、−2。派生件另测 `trap_access(32)` 和 `trap_access(-1)` 的数组越界、随后读写、关闭重建及另一实例全部 32 个单元 |
| 递归与回收 | 两种原始 nodes 编码均经过 P17–P19 后执行 P16 相同的 514 次调用序列。与 V8 比对 phase、返回、hash 和恢复。逐次记录临时根、峰值和清理时点。两个局部根释放后可单独观测环，512 次 trap 均应在返回宿主时恢复临时根基线 |
| 变体与反例 | 改变运算常数、数组长度、类型编号等并重算预期。加入引用别名、空解引用和 start 失败的用例。原模型与 [V8 对照](../loader/next/p14/v8.mjs) 分开执行。针对错误结果、遗漏释放、过期句柄各保留能检出错误的测试 |
| 调度与取消 | 隔离进程设外部超时，分别在 `GOMAXPROCS=1` 和多 P 下测长整数循环与 helper 密集循环。记录其他 goroutine 进展、GC 请求/完成相对调用的时间、取消延迟和实例状态，区分显式轮询、回调、退出后恢复及可证实的异步抢占。单独记录取消开关与对应开销 |

先保存首个分歧的输入、调用号、实例、期望、实得、trap 类型、原始错误和可定位的源偏移。回调中主动 GC 无法证明纯机器码循环可被抢占。仅将语义和根检查通过的输入与模式送入 P21 的速度对照。L 组还须通过 P16 的调用边界检查，并在 P18 产物上复验对应的 helper 契约。调度或取消失败单独影响相应部署场景的推荐。

## P21 · 比较端到端收益和进程成本

### 先把常驻与并发成本测清楚

- 在有界的新进程内分别测同一 compiled module 多实例、相同输入的顺序与并发冷 miss、共享缓存与各自缓存、不同字节的多模块序列。用同步起跑的同键请求检查是否产生重复编译或链接。先记录原始行为，再测可选的请求合并。[缓存二次检查](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/runtime.go#L126-165) 发生在 [Link](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/compiler/compiler.go#L262-276) 之后，重复发布是待验证假设。
- 分开记录 host 与 guest 的编译次数、Link 或可核对的注册计数、可执行映射、Go heap、RSS、峰值与关闭后留存。按加载数列曲线并给出每次新增量。记录内存限额、截止条件及停止原因。无法直接观测的列标明缺失或代理指标。代码无界增长的路径只考虑有界模块集合或可轮换的工作进程。
- [编译工作区](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/COMPILER_MEMORY.md#L3-29) 同时用 Go 堆和堆外存储。分别测默认单 worker、可配置的多 worker 与多请求并发。记录实际 translation unit 数量，只有一个单元时无法说明模块内并行加速。按同工具链、同构建参数和等价最小宿主报告二进制增量。没有同口径 G 数据就不估算相对 G 的体积比例。

### 再比较每个工作负载

使用 [P14 的 14 个负载点](../loader/next/p14/series.py#L24-L39) 与 [实际调用顺序](../loader/next/p14/series.go.txt)。每两组在每个负载点运行 30 对，先后顺序各 15 对。主对照为 I 与 L-I、L-I 与 L-C、L-C 与 L-Q。缺失某组时补充仍有效的组合，并注明原因。

- 分别测进程启动到首次结果，以及 runtime 已初始化时从收到原件到首次 `used(0)` 和整段负载完成。分列 host 初始化与 helper 注册、解码校验、lowering、后端编译与链接、实例化及 start、首次调用、热调用和缓存命中。无法拆分的阶段合并标注。冷样本使用独立进程，缓存试验另列。
- 每对的短操作次数和计算次数相同。一次短操作依次调用 `reserve` 和 `used`，一次计算调用 `work(4096, 57+i)`。核对 balance、checksum 与后端实际模式。另测引用分配密集、连续 trap 和匹配的空 helper 调用。计数探针、强制 GC、进程跟踪与日志移出计时路径。交付逐次 CSV、环境和可重复汇总，报告 p50/p95、配对差、胜次与顺序分组，保留失败和超时。
- `work` 的整数循环只能代表该负载。若 L-Q 的热执行更快，仍须列出包含编译和常驻成本的适用范围。只有相同负载在两种执行顺序下都有可复现收益，且资源约束可满足，才推荐切换。若成本集中在 helper，优先用 [P14 的 go-quickjs](../loader/next/README.md) 做直接 WasmGC JIT 对照。若负载没有明确收益，可保留 I。单次交叉点不作为自动切换阈值。

## G 支线 · P15-G 的 ABI 验收与 P16-G 的重启条件

**本轮 agent 执行 P16–P21 的 L 路线。** 以下五项是原生 Go 帧支线的后续验收，不阻塞 L。只有需求明确涉及动态帧直接持有唯一 Go 指针、Go 逃逸分析或无轮询抢占时，再启动 G。两条路线分别记分。

### 已核实的缺口

- [P1 固定的 goloader 及补丁](../loader/repro/setup.sh#L24-L41) 在部分路径保留 ABI，但 [builtin 解析](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/obj/readobj.1.16.go#L42-L48) 丢弃了 `BuiltinName` 返回的 ABI，[宿主注册](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/register.go#L90-L115) 会在缺少对应名称时给 `.abi0` 和 `-fm` 创建别名。[Go Linker 的命名规则](https://github.com/golang/go/blob/go1.27.5/src/cmd/link/internal/ld/symtab.go#L825-L856) 使无后缀 ELF 名称无法独立证明 ABI。这是静态审查发现的歧义，尚无证据表明 P1–P7 已发生错绑。
- [当前入口检查与 Func[T]](../loader/repro/probes/common/load.go#L34-L70) 能检查代码范围与部分 PC 元数据，无法证明签名和闭包环境匹配。Go 1.27.5 的 [函数值入口要求](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/ssagen/ssa.go#L3058-L3071) 是 ABIInternal。[函数值](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/abi-internal.md#L354-L365) 指向以 PC 开头、可带捕获环境的对象。amd64 间接调用时，[RDX](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/abi-internal.md#L404-L415) 传递这个对象的地址。保留 [P6 的工厂调用](../loader/repro/compiler/host6.go.txt#L80-L105) 和 [NewGuest 创建闭包](../compiler/guest.go.txt#L21-L24) 的分工。

### 重启 G 后的五项验收

| 编号 | 必须交付的证据 |
| --- | --- |
| P15-G.1 · 符号解析 | 从 [goobj 的 SymRef](https://github.com/golang/go/blob/go1.27.5/src/cmd/internal/goobj/objfile.go#L365-L404) 追到目标定义或 [builtin 表](https://github.com/golang/go/blob/go1.27.5/src/cmd/internal/goobj/builtin.go#L19-L23)，保留包、精确符号、类别、目标 ABI 与来源。宿主提供与构建版本绑定的入口清单。覆盖同名双入口、单入口和索引缓存往返。禁用去后缀猜测。无法确认的外部调用在注册前拒绝 |
| P15-G.2 · 双向桥接 | 对已知签名使用工具链生成或已审查的桥接。Linux/amd64 上核查 [从 ABI0 调入或返回 ABIInternal 时清零 X15、从 TLS 恢复 R14](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/amd64/ssa.go#L1326-L1344)，保存反汇编和多参数、多返回、混合指针与标量的正向测试。[写屏障等专用入口](https://github.com/golang/go/blob/go1.27.5/src/runtime/asm_amd64.s#L1288-L1305)按独立调用约定处理 |
| P15-G.3 · 函数发布 | 核对工具链、模块身份、精确签名、入口种类和上下文需求。只将已核准、不需捕获环境的 ABIInternal 函数作为直接工厂入口。ABI0 目标须经签名匹配的 ABIInternal → ABI0 桥接才能作为 Go 函数值调用。`-fm` 方法值需 receiver，闭包需真实环境。不能从单个 PC 构造这些上下文。验证两个工厂实例与旧版本闭包在切换后互不串用 |
| P15-G.4 · 栈与 GC | 仅对正向样例，在独立进程中覆盖回调重入、扩栈、活引用跨 GC、panic 展开与恢复、并发读取和版本切换。与同源静态函数对照返回值、根的存活与释放、回溯和旧入口行为，保留 P3 与 P8 的独立对照 |
| P15-G.5 · 拒绝路径 | 从第一项起同步测试错误 ABI、未知 ABI、同宽异签名、入口种类错误、缺失捕获环境和过期索引。只改测试描述与解析输入，绝不跳转到错误入口。逐项记录拒绝阶段、错误、注册数、常驻额度和旧入口复查。可预检的错误必须在注册前失败，注册数及常驻额度不增加 |

五项通过后再进入 **P16-G** 的进程级注册与预算整合。注册后才发生的独立故障沿用 P9 的保守结算，保留已注册资源的账目，不能报告为已卸载。保留 P10 宿主、[P11 索引](../loader/next/p11/index.go.txt#L53-L63)、P12 优化开关与 P13 批量注册回归。G 通过同一真实输入的语义验收后方可参加速度对照。
