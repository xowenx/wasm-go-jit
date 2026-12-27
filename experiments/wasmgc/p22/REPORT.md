# P22 · Go 宿主直接运行 WasmGC 的选型

**当前选 go-quickjs 的 `wasm` 包。** 在必须保留官方 wazero 的场合，已支持的输入先用现有 lowering 加 Wazevo（L-C）。暂缓给 Wazevo 增加原生 WasmGC，不重启 Go Compiler + Loader（G）。

| 决定 | 依据 | 什么会改变决定 |
|---|---|---|
| **直接采用 J，有条件** | Linux/amd64、锁定 Go 版本、可信模块、以数值跨 host API 的场景。解释模式（J-I）与编译模式（J-C）都能接收四份原件或变体。优先拿到首次结果时选 J-I，整数计算量较大时选 J-C | 若必须使用官方 wazero、必须把非空具名 GC 对象从 Go 原样传回、要求立即清掉所有物理根，或业务要求每次均有原生执行保证，当前 J 不能直接满足。若要求已取消请求绝不进入 guest，先在宿主查取消，另定竞态与副作用契约 |
| **暂缓修改 Wazevo** | 真实业务的跨界次数和完整耗时都可以先从转换层降低。官方入口接受原件与后端直接改写 Go 对象是两项不同需求 | 若必须由官方入口直接验证原件，先评估共享前端。若还要求在生成代码中直接操作 Go 对象，且同输入实测说明改进 lowering 后跨界仍是主要瓶颈，再评估后端原生引用操作 |
| **不重启 G** | 两条现有路径均能让 Go GC 扫描对象图，普通宿主代码已经能生成写屏障。当前没有依赖原生 Go 帧才能成立的验收项 | 只有要求 Go runtime 直接识别和管理 guest 帧，且 J 和可行的 Wazevo 设计均达不到明确的栈扫描、调度或调用约定要求，才另行立项验证 G |

**本轮只验证一个机制。** 在 442 B MoonBit 原件上合并全局对象到数组的访问链，成功的 `reserve + used` 从 24 次 helper 调用降到 6 次，未改 Wazevo。两轮中，1,024 对热短操作的中位耗时从 2.84 / 3.04 ms 降至 1.19 / 0.99 ms。计入准备工作的两个完整负载点仍由 J-C 领先候选。保留历史数据和 GoEngine 默认配置，未运行 L-Q 或 G。

[业务原型](#moonbit-业务访问链) · [配对结果](#两轮配对结果) · [调用路径](#两条调用路径) · [根与写入](#最后一个强根在哪里) · [取消](#调度和取消) · [代码生命期](#代码何时可以释放) · [转换层选择](#两次复制是否需要改引擎) · [复核](#复核方法)

## 证据范围

2026-12-27 UTC，在 `research/wasmgc-p22` 从 [9e7d61765036](https://github.com/xowenx/wasm-go-jit/commit/9e7d61765036ded897679e087561dc545b9d23fbf8c2a1784847cf029b38d6de) 开始。它在 [P21 基线 f95942af](https://github.com/xowenx/wasm-go-jit/commit/f95942afc3818b81bf390f0d7ce37170478f04870d79e95f935725365a6bb273) 上只新增 [README](README.md)、[TRACE](TRACE.md) 和[任务书](AGENT_PROMPT.md)。[上轮报告](../REPORT.md)给出历史实验的口径。本轮主机为 [Linux/amd64，Go 1.27.5，GOAMD64=v1，CGO_ENABLED=0](evidence/environment.txt)。未测 darwin/arm64 或其他 Go 版本。

- **锁定来源**　[J](../direct/records/build/module.info) 为 go-quickjs `2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454`，同一 `quickjs_jit` 构建用[两种配置](../lab/host/j/backend.go.txt)。[W](../smoke/records/build/origin-github.com-tetratelabs-wazero.log) 为 `github.com/tetratelabs/wazero v1.12.0`，提交 `2ab480b55fa408d6b35df97fe32a60d08bd6e201`。L-C 使用[官方 compiler 配置](../lab/host/w/backend.go.txt#L8-L15)。已验证两个模块缓存与锁文件。
- **本轮执行**　复核字节、固定源码和两轮归档，检查宿主构建时生成的屏障，运行固定版本已有的定向测试。原始输出在 [evidence](evidence/)。另在隔离副本验证一条业务访问规则，只重测选型所需的三个窗口组合。见 [P22 运行环境](records/build.json)、[源码](fusion/)和[原始记录](records/)。上游测试自带的输入与本仓库 `nodes` 分列。
- **历史观测**　P15-J 的对象和分派探针、P18 产物、P19 的生命周期用例、P20 差分和 P21 的独立诊断各有自己的分母。诊断能支持同配置下的路径判断，不能证明每个无探针进程的每条指令处于同一层。

### 哪些机制值得复用

| 关注点 | 可复用的设计 | 依赖具体实现或仍缺的证据 |
|---|---|---|
| 引用持有与清理 | [根与数值分开](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L210-L241)，[按调用管理临时编号](../lab/roots/roots.go#L14-L35) | J 的槽数与 L 的编号数不能互换。[逻辑清空后](../direct/records/details.csv#L182-L193)仍可能有物理根 |
| 字段写入 | [分开处理初始化与覆盖](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/gc.go#L253-L266)，让 Go 编译器处理[宿主赋值](evidence/l-wb.log#L7-L10) | J 的屏障桥依赖其栈约定。没有单次写入时的 GC 阶段记录 |
| 调用与返回 | 由[独立的重入帧](../lab/host/lower/provider.go.txt#L147-L159)保护外层引用 | Wazevo 要[换栈和恢复](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_entry_preamble.go#L48-L104)。未验证 J 在同一个 `nodes` 环上重入 |
| 调度与取消 | 入口预查加[循环内检查](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/frontend/lower.go#L1353-L1366)，退出时清理 | 不能依赖回调频率保证取消时限。[短调用预取消](../lab/records/final/short/results.csv#L11-L55)已有失败 |
| 代码驻留 | [活动层](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L416-L529)或[调用对象](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/module_engine.go#L197-L225)持有待恢复的版本 | J 的淘汰与 W 的缓存删除语义不同。[关闭后仍有驻留](../residency/README.md#L30-L45) |

## MoonBit 业务访问链

**只改变 lowering 和 Go helper，就能将一次成功的 `reserve + used` 从 24 次导入降为 6 次。** Wazevo 仍只看到普通 Wasm。这个结果改变了保留官方 wazero 时的优化顺序，尚不足以改变默认的引擎选择。

### 为什么选这条规则

P21 [热整数计算](../lab/SERIES.md#L148-L150)和[带循环的空回调](../lab/SERIES.md#L173-L175)都是 L-C 领先 J-C。[热短操作](../lab/SERIES.md#L140-L144)与[频繁成环](../lab/SERIES.md#L165-L168)则相反。空回调没有建表、查找、检查和释放那组工作，不能用其平均值给业务拆账。从 `nodes` 追到的 `copy + copy + set` 在 [442 B 主程序](../../loader/next/artifacts/p14/original.wat)命中零次。真实业务提供了另一条可能改变选型的证据。原版热短操作约为 J-C 的 3.7 倍，而这里的四次导入可以合为一次，且能省去两个临时编号。能否反转热调用或完整负载的顺序，不能凭次数判断。

| 选择 | 能减少什么 | 约束和判定 |
|---|---|---|
| 缩小编号或改变表结构 | 表内操作的成本 | 保留相同导入时跨界次数不变。对象仍需由类型化存储保活，编号复用还需区分代际和重入帧。未实施 |
| 证明临时值只被消费一次 | 编号分配、复制和释放 | 可以沿用已存在的全局强根。分析本身不会删除导入。活出基本块、跨调用或共享的值还需物化 |
| **把一次完整访问合为一次私有调用** | **同时减少跨界和中间编号** | 本轮唯一原型，使用上一行的局部证明。保留实例的根表与 Go 对象布局。同一 helper 内完成读、检查和最终数组操作 |
| 跨调用缓存解析后的对象 | 潜在的重复查找 | 当前全局可被覆盖，回调能重入。缓存要处理失效、持有期和关闭。选用每次重新取值，未缓存 |

[实现前约定](https://github.com/xowenx/wasm-go-jit/commit/9f6a372204b3f7f6541a8791788f7b0316a0432e78bf83db0705e6b0511cc19e)要求两轮两种顺序都支持候选胜过原 L-C、J-I 和 J-C，才将对应窗口首选改为候选。以下称它为 `fused`，这是[仅用于实验的补丁](fusion/path.patch)。两个 L 进程的真实模式都叫 L-C，按产物、清单摘要与构建位置分别核对。

### 规则和所有权

1. [匹配已通过类型验证的指令](fusion/path.patch#L15-L66)，从 `global.get → ref.as_non_null → struct.get` 取得一个 i32 数组。只接受结果直接进入 `array.len/get/set`。中间允许纯 i32 的 `local.get`、`const` 和 `add`。相对栈深从零开始，每次相加已有两个独立参数，结束时分别有 0、1、2 个数值。可据此证明计算不消费先前的栈内容，且不会先触发另一个 trap。禁止跨越可能 trap 的算术、内存访问、调用、分支和赋值。非命中继续生成完整原指令序列，命中与否可以从清单和源映射复核。
2. 前三条指令各发一个常量，携带全局索引、非空检查和取字段的原始位置。结构类型、字段号属于绑定。数组操作发出唯一的调用并附上原位置。原参数计算留在 Wasm 内。原件与候选的 14 对产物均[逐指令核对位置连续性](verify.py#L234-L259)。[原版](records/L-C/products.json.gz)和[候选](records/fused/products.json.gz)均保存完整输出字节的十六进制和描述符，映射区间是左闭右开的文件偏移。
3. [Go 侧](fusion/path.patch#L68-L104)在原有实例与帧检查后取 `globals[g] → Links[f] → Elements`。全局保活结构体，字段保活数组。使用类型化 Go 局部变量，不返回中间编号，不删除原根。每次重新取两条边，保留 canonical 类型、null、无符号越界、可变性检查。写入的是 i32 元素。没有把指针写屏障搬入 Wazevo。结构字段赋值和全局覆盖继续走原有 Go 路径。
4. 对照执行时，`global_read` 给结构体发一个编号，`nonnull` 检查但不消费，`get` 消费它后给数组发新编号，末次操作消费后者。成功时每条链共两次发号，最大同时在手的编号可以只有一个。两侧原件诊断峰值均为 1，均分配 6 个对象。不能从峰值推导总发号次数。候选保留 start 的编号操作，按[进程单调发号](../lab/roots/roots.go#L59-L78)的规则会推迟资源耗尽。也多用两个数值操作数，仍受[输出再验证](../lab/front/emit.go#L407-L420)的[栈和累计快照限制](../lab/front/validate.go#L70-L81)。不承诺两个转换版本接受的所有边界输入相同。

适用范围是两边均已验证、编号额度充足、按现有宿主串行调用的受信模块。没有把中间观测点、外部变更或并发写入视为可随意越过的操作。没有做按函数、偏移、摘要或特定字段号特判。无需新的 IR 类型或非公开 Wazevo API。

### 调用数与语义

| 442 B 原件的成功路径 | 访问链数 | 原 L-C | fused |
|---|---:|---:|---:|
| start | 0 | 3 | 3 |
| `work` | 0 | 0 | 0 |
| `used` | 2 | 8 | 2 |
| `reserve` | 4 | 16 | 4 |
| 1,024 对短操作本身 | 6,144 | 24,576 | 6,144 |
| 完整进程，含 start 和首次 `used(0)` | 6,146 | 24,587 | 6,149 |
| 热调用诊断进程，另有 32 对预热 | 6,338 | 25,355 | 6,341 |

前三个导出函数的调用点来自[产物解码](evidence/summary.txt#L21-L25)。`used` 的两条链从 173 和 190 开始，`reserve` 从 219、258、295、312 开始。295 到 309 的写路径含三次读 local 和一次相加。[原版](records/L-C/emit.log#L4)为 602 B、9 项导入，[候选](records/fused/emit.log#L4)为 534 B、6 项导入。静态导入项、动态调用和临时编号数量彼此不同。表中短操作窗口按成功路径展开。[首轮](records/first/diagnostics.csv)和[第二轮](records/second/diagnostics.csv)在独立诊断进程里实测总数，差额与预热和初始化逐项相符。计时进程不加计数。

- [业务完整动作](records/business.csv)含拒绝分支、两实例和重建。1,742 项原件动作的实际回调 14,161 → 3,547，与 `3 × 3 + 3,538 × 每条链的调用数` 一致。472 B 变体 14,177 → 3,551，两次越界均报告原始偏移 351。改变长度的输入 10,721 → 2,687，改变常量、重排函数类型的输入与原件同数。负参数或提前拒绝不一定执行整条成功路径。
- 正式验证每侧 [31 个语义进程](fusion/run.py#L167-L187)。分别取[原版](records/L-C/semantic.json.gz)和[候选](records/fused/semantic.json.gz)的 7 份差分输入。每侧共用同一二进制，普通组与诊断组各执行 9,262 个动作，含 524 个预期 trap。两侧逐条核对结果、状态、阶段、临时根及异常首行，函数重编号后的栈文本另存。业务和 `nodes` 复用 [P20 模型和 V8 档案](../lab/records/final/p20/oracle/)，[新测试输入](fusion/witness.py)由[V8 独立执行](records/witness-v8.json)。宿主只收到调用序列，期望结果留在外部校验。
- [26 项专门动作](fusion/witness.py#L55-L90)覆盖非零全局索引、同数组的两个字段、通过一边改写再从另一边读取、替换字段、清字段、清全局、null 与越界原始位置和恢复。在索引计算中调用会替换字段的函数时，必须仍读到取值时的数组。另有除法反例，接收者为空时应先报非空检查错误。这两条路径保留原转换。`nodes` 的产物字节未变，重验两次 42、中间 512 次 trap 与恢复、漏根、重入、取消、单根存活。它与 `dense` 的覆盖和释放检查都属于回归。
- [候选 ABI](fusion/path.patch#L1-L5)独立版本。复用真实 [Open 和 Cache.Bind](fusion/contract_test.go.txt#L13-L72)拒绝旧产物和旧清单，热缓存中保留原绑定。442 B 候选的导入签名各不相同，不能从通用测试通过推断错绑检查已执行。另用同签名、不同字段的两个 `path_read` 在注册前交换字段，核实拒绝后正确绑定仍命中。见[单元记录](records/fused/unit.log#L19-L34)及 V8 对[原版](records/L-C/v8.jsonl)、[候选](records/fused/v8.jsonl)的独立验证。

### 调度与失败记录

- 沿用 [P21 sched 宿主](../lab/host/schedule.go.txt#L34-L156)，[新输入](fusion/witness.py#L31-L45)在循环内从数组取递推增量。纯整数 `work` 和 `dense.churn` 都未命中本规则，无法单独检验减少回调的影响。核对原版每轮 4 次、候选每轮 1 次，结果仍按独立的整数模型验证。按开关分别检查预取消与在途取消。
- [首次校准](records/calibration/)同跑 1,048,576 轮，单 P 条件下[原版](records/calibration/L-C/schedule.json.gz)的 4 次强制 GC 均在调用内返回，[候选](records/calibration/fused/schedule.json.gz)的 4 次都在调用内请求，调用结束后才返回。两侧 P=4 均为 4/4。**候选单 P 的短窗口没有覆盖完成事件。** GC 总次数增加也不能补足这条证据。
- [先记录调整理由](https://github.com/xowenx/wasm-go-jit/commit/9cd2a63aa707599ae334e321c7557095f3feffdc34015fb660c06f7ba3f81c8d)，双方仅将 P=1 的 GC 组等量延到 4,194,304 轮。[正式结果](records/schedule.csv)每侧 20 个进程，8 次 GC 均观察到调用内完成，退出后临时根都为 0。8 次执行中取消均在调用内发出，其中开启检查的 4 次中断、关闭实例并重建，关闭检查的 4 次正常完成并复用。另 4 次预取消同样按开关分别处理。不能由此承诺短窗口完成、取消时延上限或减少回调对调度没有影响。
- 试跑发现三项复核脚本问题，未改引擎或候选来处理。首次[异常行匹配](records/calibration/offset-check.log)漏读 wazero 恢复后缀，现比对包含索引、位置和后缀的完整首行。首次[初始化扣除](records/calibration/count-check.log)漏算一次 `copy`，从产物复算为 7 次。[补录零导入对照](records/calibration/zero-import/check.log)时曾索取不存在的根统计，[零绑定不会注册 provider](../lab/host/lower/install.go.txt#L55-L58)，现核对无根统计、零回调、零导入、字节不变及版本拒绝。分别保留[初始语义数据](records/calibration/L-C/semantic.json.gz)和[零导入记录](records/calibration/zero-import/semantic.json.gz)。进入计时前，正式组全部通过。

### 两轮配对结果

[预先设定](PLAN.md)每轮 9 组比较，每组 30 对新进程，AB、BA 各 15 对。P=4，计时关闭 `WithCloseOnContextDone`。按 P21 的[顺序判据](../lab/series.py#L30-L55)，每轮两个顺序分别要求配对差中位数同向且对应侧至少胜 8 对，两轮方向一致才记为领先。一次比较的两侧用同一 442 B 原件。两轮共 1,080 个计时进程，另有 24 个独立诊断进程。诊断确认 Wazevo、原生或解释分派，计时进程本身无分派探针。每份记录均核对模式、摘要、结果和计时范围。

下表单位 ms。两列是原 L-C 与候选**直接配对**的各自 p50。最后两列来自另外两组独立配对，写明领先的一侧。表内“完整”从 runtime 已就绪后接收原件到全部业务完成，包含转换、绑定、编译、实例化与首次结果。“热”排除上述准备和预热，短操作与整数计算分窗。

| 窗口 | 首轮 L-C → fused | 次轮 L-C → fused | 两轮 L-C 对照 | 与 J-I 配对 | 与 J-C 配对 |
|---|---:|---:|---|---|---|
| 热短操作 1,024 对 | 2.837 → 1.191 | 3.043 → 0.991 | fused | J-I | 未定 |
| 热整数计算 64 次 | 0.378 → 0.408 | 0.380 → 0.413 | 未定 | fused | fused |
| 完整 1,024 对，不追加计算 | 4.005 → 1.974 | 4.138 → 2.312 | fused | J-I | J-C |
| 完整 1,024 对，再计算 128 次 | 5.711 → 3.135 | 4.826 → 3.025 | fused | fused | J-C |

[判据与两轮数据](records/decisions.csv) · [首轮各顺序与 p95](records/first/paired.csv) · [第二轮](records/second/paired.csv) · [首轮进程](records/first/processes.jsonl.gz) · [第二轮进程](records/second/processes.jsonl.gz) · [首轮诊断](records/first/diagnostics.json.gz) · [第二轮诊断](records/second/diagnostics.json.gz)

**为什么仍选 J。** 热短操作候选对原 L-C 分别胜 28/30、29/30。与 J-C 配对时首轮 AB、BA 的 `fused − J-C` 中位差分别为 +138 和 −35 µs，方向不稳。与 J-I 配对时两轮都由 J-I 领先。热计算由 Wazevo 领先两个 J，但计算函数没有命中合并，原 L-C 与候选也无稳定方向。没有一个窗口满足更换首选的全部条件。

对两个完整业务点，候选到首次结果的配对差中位数比 J-C 长 0.68–0.69 ms。再计算 128 次时，单独计算窗口候选较短约 0.22 和 0.25 ms，完整耗时仍比 J-C 长 0.62 和 0.52 ms。各段中位差不可直接相加。首次结果包含启动阶段，不能与首次调用本身混用。原版到候选既改变了进入 Go 的次数和编号操作，又改变了导入表与产物大小。只确认**这条合并规则的总体效果**，没有测出单次跨界、单个编号或未来原生 Wazevo 的独立价值。

## 两条调用路径

从同一个 [247 B 原件](../../shadow-stack/nodes.wasm) 的 [probe](../../shadow-stack/nodes.wat#L12-L37) 出发。其 SHA-256 以 `5fd12ef16ba1` 开头。L-C 消费的 [467 B 产物](../lab/records/final/p18/products/nodes.wasm) 以 `3023c4c952f6` 开头。[清单](../lab/records/final/p18/products/nodes.json#L1-L4)与 [P20 两份记录](../lab/records/final/p20/comparison.csv#L113-L115)可对齐完整摘要。下面的图表示普通成功路径，出现异常时不经过后续 phase。

```mermaid
flowchart TD
    A["nodes.wasm · 247 B"] --> J["J-C · 验证原件，实例化"]
    A --> L["L-C · 验证和 lowering，或打开已核对的 P18 产物"]
    J --> J1["Call → Invoke → callGeneric → runNative"]
    J1 --> J2["enterNative · 保留 Go 栈位置，另用数值槽和引用槽"]
    J2 --> J3["建立 A、B 和双向边"]
    J3 --> J4["ExitCall → Go hostCall → phase"]
    J4 --> J5["按活动版本恢复，执行 burn 和后续读取"]
    J5 --> J6["ExitReturn → 取结果，归还 exec"]
    L --> L1["绑定清单 → Wazevo 编译普通 Wasm → 实例化"]
    L1 --> L2["Call · 打开根帧，切换到字节栈"]
    L2 --> L3["copy、copy、set 等导入经 GoModuleFunction 操作根帧"]
    L3 --> L4["同一调用边界 → env.phase"]
    L4 --> L5["恢复 guest 栈和恢复地址，执行 burn 和后续读取"]
    L5 --> L6["返回 Go → 检查根帧并 Reset"]
```

**J-C。** [解码器](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/decoder/module.go#L583-L629)处理隐式和显式递归组，[指令验证](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/decoder/funcbody_prefixed.go#L494-L563)核对构造参数、字段和可变性。导出函数经 [Call 与 Invoke](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/module.go#L219-L234) 取得 [exec](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L273-L297)，[callGeneric](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/call.go#L173-L194) 分配数值与引用区。[run](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/call.go#L22-L62) 尝试原生分派，缺少代码、接近深度上限或进入前已淘汰时可转解释执行，循环另有 [OSR](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1047-L1083)。[enterNative](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1230-L1326) 登记活动层，传入 L、R 与各自边界。生成代码遵守[不移动硬件 SP 的约定](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/README.md#L10-L18)，guest 内部调用另有返回栈。

[导入调用](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/compile_amd64.go#L425-L495) 退出到 Go。引擎[保存现场并分派](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1368-L1401)，从 [rchunks 恢复类型化视图](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1485-L1497)，经 [jitCall](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1603-L1623) 和 [hostCall](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/call.go#L198-L238) 调 `phase(i32)`，再恢复生成代码。`burn` 已链接且空间足够时可留在原生层。分配慢路径和写屏障桥可以在一次原生入口内完成，并非每次进入 Go 都对应一个 `ExitCall`。

**L-C。** P18 的 [LowerStages](../lab/front/emit.go#L246-L294) 翻译原件并重写索引。P19、P20 语义对照通过 [Open](../lab/front/bind.go#L33-L48) 核对同一份已生成产物，P21 业务流程在进程内做转换。[安装器](../lab/host/lower/install.go.txt#L19-L78) 校验绑定、注册导入并在编译后复核，再由[宿主](../lab/host/main.go.txt#L122-L159)在 start 或导出调用前打开根帧。[外层帧](../lab/host/lower/provider.go.txt#L68-L76)在实例化准备阶段创建，[普通调用复用已清理的帧，重入时另建](../lab/host/lower/provider.go.txt#L147-L159)。原函数索引 0、1、2 对应产物 0、7、8，分别是 `phase`、`burn`、`probe`。

Wazevo 的 [callEngine](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L21-L34) 持有 `[]byte`。amd64 [入口](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_entry_preamble.go#L48-L104) 保存原栈并切换到这块栈。[导入跳板](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_go_call.go#L173-L191)保存 guest 现场和[恢复地址](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_go_call.go#L316-L334)，恢复 Go 栈。[退出循环](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L415-L428) 将参数视图交给 [GoModuleFunction](../lab/host/lower/provider.go.txt#L172-L196)，校验当前 activation 和实例，分派 `phase` 或 `Frame.Apply`，然后[切回并恢复执行](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_entry_amd64.s#L14-L29)。P20 的 [J-C](../lab/records/final/p20/raw/nodes-J-C-diag.json.gz) 与 [L-C](../lab/records/final/p20/raw/nodes-L-C-diag.json.gz) 各自 `raw.stack_evidence` 记录了进入 Go 的现场。L-C 只采第一次回调，在私有 helper 处，不能把它标作第一次 `phase`。

## 最后一个强根在哪里

`probe(n, trap)` 用 17 构造 A，用 25 和 A 构造 B，再写 `A.next = B`。B 早已有回到 A 的边。`phase` 只收一个阶段号，不替 guest 持有这两个对象。引用数、非空槽数和仍存活对象数是三种量。

| 原件上的位置 | J-C 的强引用和执行 | L-C 的强引用和执行 | 证据 |
|---|---|---|---|
| 建立两个对象 | Go 持有的 `exec.rchunks` 为 `[][]Ref`。每个 Ref 有指针和 payload。池移交给结果槽，两个 local 各留一引用 | `activation.frame.live` 把非零编号映到 `*Object`，`Links[1]` 持有另一个对象。0 为 null。此程序只有数值全局 `hash` | [Ref](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/ref.go#L5-L14) · [取槽](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L210-L241) · [对象和帧](../lab/roots/roots.go#L14-L57) |
| 155–162，形成环 | baseline 将两个 local 复制到引用操作数槽，检查接收者，再写字段。没有为复制创建新对象 | 两次 `copy` 各发新编号，`set` 消费临时编号，保留两个 local 的编号。峰值 4 个编号、2 个对象 | [本地引用指令](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs.go#L275-L289) · [字段操作](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/gc.go#L105-L141) · [转换](../lab/front/emit.go#L190-L227) · [宿主](../lab/roots/roots.go#L146-L192) |
| trap 分支，167 | 已成环，未调用 phase。记录函数 2、偏移 167。错误交给 Go，逻辑槽归零，底层仍有 4 个指针，指向两个对象 | 产物 326 处 `unreachable`，Wazevo 展开并返回错误。local 的正常尾部释放未执行，外层 defer 使 2 个临时根变为 0 | [J 记录](../direct/records/details.csv#L190-L193) · [源映射](../lab/records/final/p18/products/nodes.json#L374-L380) · [W 恢复](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L273-L324) · [L 记录](../lab/records/final/p19/roots.csv#L25-L27) |
| 正常 phase 1–2 | 先清 b。语义上只需 a → A → B，诊断数到两个非空槽 | 唯一编号属于 a。强制 GC 前后两对象身份及双向边仍有效 | [J 快照](../direct/records/details.csv#L182-L183) · [L 快照与断言](../lab/host/lower/lifetime.go.txt#L95-L117) |
| phase 3–4 | 由 `a.next` 取回 b，清 a。语义上只需 b → B → A，仍有两个非空槽 | 读字段时先把结果存入独立编号，随后释放 a。只余 b 的编号，环仍在 | [WAT](../../shadow-stack/nodes.wat#L25-L32) · [J 快照](../direct/records/details.csv#L184-L185) · [L 原始事件第 24 条](../lab/records/final/p19/events.jsonl#L24) |
| phase 5–6 与返回 | 已算得 42，清 b。无语义活引用，仍有 1 个非空槽。返回后活动槽 0，底层余 1。首次正常返回后两轮 GC 的有效弱引用数为 2、0 | 两个 local 都为 0，map 为空。正常序列的 phase 5，弱引用有效数从 2 到 0。两个空 local 到函数末尾仍各有一次 `drop(0)` | [J 快照](../direct/records/details.csv#L186-L189) · [L 尾部](../lab/front/emit.go#L149-L183) · [L 弱引用](../lab/host/lower/lifetime.go.txt#L18-L51) |
| 回调重入 | 外层 exec 与活动层尚在，内层 Invoke 另取 exec。传递原 host context 或派生 context 来继承深度和栈余量，同预算时共享本次执行额度 | 外层帧随 context 保持可达。重入创建独立 map，校验调用者，另取导出函数句柄。内层 trap 或另一个实例的调用不应消费外层编号 | [J 调用上下文](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L350-L369) · [L 帧](../lab/host/lower/provider.go.txt#L137-L161) · [重入与旧编号反例](../lab/host/lower/lifetime.go.txt#L156-L216) · [W 的调用约束](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/api/wasm.go#L375-L381) |

**J 多出来的槽是什么。** 按 [local 布局](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs.go#L31-L75)、[操作数位置与 pop](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/stack.go#L45-L87) 和 [ref.null](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs.go#L229-L235) 推导，两个引用 local 占 R0、R1，后面按操作数高度留 R2、R3。取两次 local 后是 `[A,B,A,B]`。pop 只缩短编译器的操作数栈，数值写在另一片区域。正常分支中，phase 1–2 预计 R0=A、R3=B，3–4 为 R1=B、R3=B，5–6 为 R3=A，来自求和时再次读取 `b.next`。这是 **baseline 源码推导**。[探针](../direct/diagnostic/roots.go.txt#L60-L78)分别数活动槽和底层槽，未记录每次 phase 的槽下标。trap 的实际目标序列 `[0,1,0,1]` 和正常路径的 2、2、1 支持此解释，不能证明只靠最后一个 local 保活。

J 退出时[重置游标并归还 exec](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L305-L347)，后续取槽时清空相应范围。池内的类型化底层存储只要可达，残留指针仍能保活对象。L 在[正常、错误和最外层关闭](../lab/host/lower/provider.go.txt#L89-L145)分别检查未释放编号、清临时 map、释放实例全局根。L 的[故意漏一个编号](../lab/host/lower/lifetime.go.txt#L82-L130)触发预期错误，清理后弱引用失效。弱引用失效只支持对象已不可取得，不能承诺固定次数 GC 后回收内存或降低 RSS。

### 初始化、覆盖与清空

**J-C 的新对象和已发布对象条件不同。** [池化构造](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/gc.go#L253-L313)先由池持有新对象，初始字段为空，输入引用由 Go GC 可扫描的操作数槽持有。满足这些条件时直接填入初值。向结果槽发布对象、清掉池内指针则要检查屏障。池空时可以通过[分配桥](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/compile_amd64.go#L169-L206)调用 [Go 补池](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_alloc.go#L47-L77) 并直接恢复，所以 `ExitAlloc=0` 不能推出没有进入 Go 分配。

对于 `struct.set`，接收者可能已有非空旧边。baseline 经 [refCopy、refPut、ptrPut](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs_amd64.go#L54-L106) 区分数值 payload 和指针。指针写入检查 [runtime 标记开关](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/barrier.go#L7-L22)。需要屏障时经[保存现场](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs_amd64.go#L124-L162)、[amd64 桥](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/entry_amd64.s#L38-L55)进入 [storeRefGo](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/ssacode.go#L619-L630)。覆盖非空旧值时要保护被删除的边，写 null 也要遵守该规则。`local.set` 写入与清空同样走引用槽操作。这里的 `nodes` 只做了一次由 null 到 B 的字段写入，后来清空的是 local，没有实测用 null 覆盖非空字段。

**L-C 沿用 Go 自己的对象模型。** [编号分配、查找和消费](../lab/roots/roots.go#L59-L117)保护所有权。`take` 删除 map 项后，helper 仍有类型化的 Go 临时变量供当前操作使用。初始化和更新都写 `Links[i]`，清字段时应写 nil，释放 map 编号只去掉一条根。Go 编译器决定指针赋值如何插入屏障，map 的删除与清理由 Go 实现。guest 的 i32 只标识编号。J 的 `uintptr`、Wazevo 的数值寄存器与字节栈均不能独立承担 Go GC 强根。

| 证据等级 | 这次可以确认的事 | 不能推出的事 |
|---|---|---|
| 构建期 | Go 1.27.5 的 `-d=wb` 标出 [J 的最终指针赋值](evidence/j-wb.log#L91) 和 [L 的根表、全局、构造、字段赋值](evidence/l-wb.log#L7-L10)。[开关测试](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/barrier_test.go#L10-L46)另行[确认](evidence/j-flag-confirm.jsonl)一次 GC 后开关关闭、连续请求 GC 时曾开启 | 一次指定写入在运行时一定走慢路径 |
| 强制路径 | [P15-J](../direct/records/upstream/tests.log) 与本轮 [TestOptGC](evidence/j-engine.jsonl#L22-L37) 包含强制进入 JIT 屏障分支和寄存器扰动。[测试开关](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_refs_test.go#L179-L194)替换[编译请求中的屏障条件](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L945-L960) | Go runtime 当时必然处于并发标记 |
| 并发回收 | 本轮上游 [relink](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_gc_test.go#L150-L172)反转链表，包含非空字段覆盖和置 null。[默认分层](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_gc_test.go#L206-L247) 与[指定优化并检查层级](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jitopt_gc_test.go#L46-L90) 两组在并行请求 GC 时分别校验 2,000 个节点的和，测试还要求 `gccheckmark` 子进程成功。[原始输出](evidence/j-engine.jsonl) 均通过 | 不能定位到 `nodes` 偏移 159 的瞬时 GC 阶段，也不证明无轮询抢占或通用并发语义 |

上游默认配置的 [nativeInstance](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_test.go#L18-L58) 只指定首次编译阈值。循环中的退出[也计入升层条件](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit.go#L56-L82)，因而这组并发测试无法证明全程停在 baseline。另一组由 [optInstance](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jitopt_gc_test.go#L15-L22) 指定首次编译即尝试优化，并在末尾检查两个函数已优化。

最终赋值由**构建宿主时**的 Go 编译器处理。未在执行 guest 时嵌入或调用 Go 编译器。Go [此次版本的开关布局](https://github.com/golang/go/blob/go1.27.5/src/runtime/mgc.go#L226-L243)虽有兼容性注释，汇编入口、寄存器保存、栈形态和慢路径仍需随 Go 与架构升级重验。

### 同一份输入，三种统计口径

- **P15-J**　[两次正常与中间的陷阱](../direct/records/details.csv#L182-L201)是 514 次调用，`probe(4096,0)` 两次返回 42，hash 先后为 1295462523、−1100062597。其间 512 次 `probe(5,1)` 都在 167 trap、无 phase、hash 不变。J-I 残留目标为 `[0,1]`。J-C 的 [514 次分派](../direct/records/dispatch.csv#L564-L575) 都从原生入口开始，优化层和 OSR 计数为 0。`Other` 没有按回调类型细分。
- **P19**　[L-C 的同一正常与异常序列](../lab/host/lower/lifetime.go.txt#L119-L154)另计实例化，共 515 帧、1,028 次对象分配、512 个预期错误。另一个进程使用新函数句柄，在外层 phase 1 先调用第二个实例，再重入同一实例触发 trap，验证外层编号、对象身份和状态，随后重建。[相关记录](../lab/records/final/p19/roots.csv#L25-L27)不能充当 J 对同一个环重入的证据。
- **P20**　各 522 项含一次重建、6 次正常、513 次成环后 trap、2 次在 `n ≤ 0` 时提前 trap。实际调用 `probe` 521 次。[J-C 诊断](../lab/records/final/p20/raw/nodes-J-C-diag.json.gz)按函数 2 的 [Go 分派入口](../direct/diagnostic/dispatch.go.txt#L10-L15)统计，521 次原生入口、6 次返回、515 次 trap、45 次恢复。对应 37 次调用退出和 8 次 poll 退出。[计数键](../direct/instrument.py#L68-L80)沿用入口索引，[另分 Call](../lab/build.py#L106-L115)。层内也可执行 `burn`，不能把 8 次 poll 都定位到 `probe` 本体。正常共 36 次 phase。多出的调用与内部 `burn` 首次未链接相符，聚合值无法逐次确定目标。解释入口、优化入口和恢复、OSR、指令退出均为 0。[L-C 诊断](../lab/records/final/p20/raw/nodes-L-C-diag.json.gz)给出 4,266 次回调。两份诊断各自的运行环境与动作都在文件中。

**三个层次不能互换。** J-I 的[寄存器解释器](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/reg_compile.go#L589-L602)允许读 local 时先记原槽，[覆盖前按需物化](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/reg_compile.go#L430-L459)，再由[字段指令](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/reg_gc.go#L208-L218)按操作数编号更新。这比 baseline 直接复制到操作数槽更接近候选的借用规则。J-C 的优化层在 [IR](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/opt/ir.go#L187-L192)中表示引用操作，[字段更新](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/opt/gc_amd64.go#L188-L198)经过 [refMove 和 barrierStore](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/opt/refs_amd64.go#L89-L191)，[新对象初始化](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/opt/gc_amd64.go#L261-L321)另行处理。P15 的[分层和回退正对照](../direct/records/dispatch.csv#L1026-L1043)来自其他负载。上述 `nodes` 诊断支持 baseline，不能从优化层源码反推它已升层。

## 调度和取消

| 时点 | J | L-C | 证据约束 |
|---|---|---|---|
| 已取消再调用 | [模块入口](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/module.go#L195-L234)查关闭状态并按配置跟踪 context。新 exec [初值](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L166-L171)为 4,096，[函数入口](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/call.go#L22-L32)、[内部调用](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/compile_amd64.go#L433-L445)和[回边](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/compile_amd64.go#L132-L139)扣计数。导入 `phase` 先退出，不经过这处内部调用扣减。短调用可以在首次检查前完成 | 打开 `WithCloseOnContextDone` 时，[入口](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L253-L264)先查 `ctx.Done()`，关闭并返回错误 | [预取消对照](../lab/records/final/short/results.csv#L11-L55)开关开启，9 个 `work` 长度中 J-I 和 J-C 各失败 8 个，L-C 全过。4,096 是已测点，非对所有函数生效的截止阈值 |
| 执行中取消 | [ExitPoll](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1376-L1383) 经 [pollContext](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L450-L459) 查询错误。关闭开关时仍可退出并复用，开启后还会[转换错误并关闭实例](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/module.go#L238-L255) | 开启后[监视取消](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L326-L338)，[循环头](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/frontend/lower.go#L1353-L1366)生成独立检查，经 [Go 侧检查](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L473-L482) 观察关闭。普通 helper 退出没有同等语义 | [长调用矩阵](../lab/records/final/schedule/summary.csv#L18-L45)按 P=1、4 及开关分别观察。J-C 两类循环各组均 2/2 中断。L-C 开启各组 2/2，关闭时无中断。每组样本很小 |
| 取消后根和重建 | 退出仍走 exec 清理。普通长循环有重建对照，未在 J 的同一 `nodes` 回调取消点逐槽复核 | [P19 在 phase 1 取消](../lab/host/lower/lifetime.go.txt#L335-L376)，请求时 1 根、错误退出时 1 根、清理后 0。实例已关，显式关闭后可用同名重建并返回 42 | [原始第 33 条](../lab/records/final/p19/events.jsonl#L33) · [根表](../lab/records/final/p19/roots.csv#L34) |
| GC 进展 | [长调用与强制 GC 窗口](../direct/README.md#L98-L107)支持调用期间有回收进展。原生段本身没有 Go 安全点 | 关闭终止检查时，P=1 的纯整数循环两次请求都未赶上调用窗口，P=4 有 2 次窗口内请求、0 完成。带 helper 的 `churn` 两配置均有 2 次完成，仍未因此中断 | [L-C 分组](../lab/records/final/schedule/summary.csv#L38-L45)及[窗口定义](../lab/host/schedule.go.txt#L146-L159)。不能把回到 Go、完成 GC、检查取消和无轮询异步抢占画等号 |

由三个 helper 减到一个会少两次经过 Go 的机会。只要没有改变原控制流，循环头检查仍独立存在。单次紧邻的两个取值之间没有业务回调，长直线序列或循环中的总体调度影响仍未知。若将来做此优化，应在 P=1、4 下分别核验开关、GC 请求与完成窗口、预取消、在途取消、清理和同名重建。入口预查只能排除当时已取消的请求，不能回滚检查之后已发生的副作用。

**沿用历史失败。** 本轮[离线复核日志](evidence/p21-check.log.gz)解压后第 76–82 行和第 95–101 行分别对应历史首轮与复跑，结果一致。P19 为 68 通过和 [L-Q 短调用预取消 1 失败](../lab/records/final/p19/roots.csv#L63)。P20 为 190 通过和 [4 项明确拒绝](../lab/records/final/p20/differences.json)，来自 I 对 `nodes`、`objects` 的两种构建，I 与 J-I 是不同引擎。额外预取消为 43 通过、20 失败，其中 16 项来自上表的 J，4 项来自 L-Q。未将这些错误算作成功，也未重启 L-Q。

## 代码何时可以释放

| 阶段 | J-C | L-C / Wazevo |
|---|---|---|
| 正在执行 | [进入前加读锁并重查是否淘汰](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1226-L1259)，活动层经实例持有 Code 和[已发布代码](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L64-L74)。[EnterAt 的 KeepAlive](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/raw.go#L116-L134)只覆盖该次进入。屏障桥仍在此次进入内部 | [callEngine.parent](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L21-L34) → [moduleEngine.parent](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/module_engine.go#L20-L40) → [compiledModule 及其代码与共享函数](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L88-L114)。导入还经 [importedFunctions](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/module_engine.go#L272-L292) 强持 host 一侧 |
| 回调期间 | [ExitCall 已放开读锁](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1303-L1360)，活动层尚在。淘汰者在写锁下沿[弱登记的 exec](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L574-L602)查活跃层的[恢复地址和返回地址](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L416-L461)，[保留命中的版本](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L467-L510)。恢复时重新加锁，用 `holding(ExitAddr)` 找原版本和偏移。弱登记本身不保活帧 | 调用循环和 defer 继续用 [callEngine](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L273-L338)，[恢复时](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L415-L428)使用保存在上下文中的恢复地址和 guest 栈现场。地址用于恢复执行，强引用链负责保活。扩栈时的 `KeepAlive(oldStack)` 只保护旧栈 |
| 返回和关闭 | 正常返回在锁内摘层，异常由[层栈清理](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L371-L405)收尾。锁定版 [CompiledModule.Close](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/compiled.go#L130-L135) 直接返回 nil。仍可达的实例、缓存和池化状态可能延迟回收。活模块还可[按预算淘汰](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L496-L529)冷代码，后续需重编或解释 | [API](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/config.go#L353-L357) 允许已有实例在途时关闭 compiled module。[删除](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L663-L702)首先影响编译缓存引用计数和索引。实例取得[现有编译结果](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L728-L751)与编译请求计数有别。关闭模块和关闭编译句柄语义不同，前者可使调用收到退出错误 |
| 何时归还内存 | [Code 的 cleanup](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L595-L631) 在不可达后才有机会运行。释放单段、[复用或退还 chunk](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/arena.go#L609-L676)、[回收地址范围](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/coderange.go#L316-L343)是不同事件 | [显式缓存](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/runtime.go#L386-L399)有独立生命周期。主体和入口前导代码由 `executablesFinalizer` 释放，共享跳板由 [`sharedFunctionsFinalizer`](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L905-L934)释放，不保证 Close 同步解映射 |

**本轮补证。** [J 的挂起与淘汰测试](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jitbudget_test.go#L391-L427)在一实例的 host 回调阻塞时，由共享同一 Code 的另一实例触发实际淘汰，再恢复并检查结果。另有[跨模块交错帧](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jitbudget_test.go#L472-L558)及[回调重入](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_test.go#L503-L538)，见[执行结果](evidence/j-engine.jsonl#L10-L21)。[公开 API 重入测试](evidence/j-api.jsonl)验证沿用 context 时调用深度受限。这些输入没有把 `nodes` 的最后一条对象边、淘汰和重入同时组合。

Wazevo 的[共享编译测试](evidence/w-lifetime.jsonl)核验[同键编译和删除](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine_test.go#L245-L284)。[回调测试](evidence/w-api.jsonl)覆盖[递归进入](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/integration_test/engine/adhoc_test.go#L352-L371)和[回调内关闭](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/integration_test/engine/adhoc_test.go#L720-L824)，后者要求收到预期的退出错误。[并发重建测试](evidence/w-reload.jsonl)验证[模块关闭后旧调用返回错误、新调用路由到新实例](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/integration_test/engine/hammer_test.go#L103-L156)。均为上游普通 Wasm，不能推出任意并发关闭共享 cache 都有相同保证。

**历史驻留观测。** 单进程各加载 64 份不同模块，相对活对照，新增匿名可执行映射在加载、保留宿主引用并 GC、丢引用并 GC、最后 GC 四个阶段分别为 [J-C](../residency/records/extended/raw/J-C.distinct.64.w1.1.json.gz) 512 → 512 → 0 → 0 KiB、[L-C](../residency/records/extended/raw/L-C.distinct.64.w1.1.json.gz) 524 → 524 → 0 → 0 KiB。J-C 后两阶段累计解映射的地址范围仍由 56 增至 64 MiB。最终进程 RSS 增量仍为 2,312 和 1,676 KiB。[原口径](../residency/README.md#L24-L54)分别用 442 B 业务和旧 322 B 夹具变体，非本次两个 `nodes` 产物。只比较各自的生命周期，不拿两组绝对值排优劣。

## 两次复制是否需要改引擎

**不需要。** 只替换 host 函数实现不会减少已经发出的三次导入。修改 P18 转换和绑定契约，就可以把三次导入合并成一次。是否连两次临时编号分配也一并去掉，是第二个问题。

### 先核对能影响什么

[逐条复核](verify.py#L57-L106)按源映射读取普通 Wasm 指令和立即数，再按清单区分私有 helper、`phase` 和内部函数。没有用字节 `10` 的出现次数代替调用数。下表两列均为 Wasm **文件偏移**，不代表机器码地址。下标从 0 开始。

| 原件十进制区间 | 原件字节 | 产物区间及字节 | 作用 |
|---|---|---|---|
| [155,157) | `20 02` | [303,310)　`20 02 41 9b 01 10 03` | 取 a，向导入 3 传编号和 155 |
| [157,159) | `20 03` | [310,317)　`20 03 41 9d 01 10 03` | 取 b，向导入 3 传编号和 157 |
| [159,163) | `fb 05 00 01` | [317,322)　`41 9f 01 10 04` | 向导入 4 传两个临时编号和 159 |

[绑定表](../lab/records/final/p18/products/nodes.json#L12-L57) · [三条源映射](../lab/records/final/p18/products/nodes.json#L339-L359) · [两轮复算结果](evidence/summary.txt#L10-L19)

| 观测范围 | 现有路径的计数 | 如果每处从三次导入变一次 |
|---|---|---|
| P19 L-C `nodes` | 正常 21 次私有调用加 6 次 phase，trap 之前 8 次私有调用。`2 × 27 + 512 × 8 = 4,150`，与[总计数](../lab/records/final/p19/events.jsonl#L24)一致 | 两条路径都过该写入，推算少 1,028 次，剩 3,122 次 |
| P20 L-C `nodes` | `6 × 27 + 513 × 8 = 4,266`。两次提前 trap 和一次重建均不走这里 | 推算少 1,038 次，剩 3,228 次。不能按 522 次写入计算 |
| P21 独立诊断 `dense` | [294 B 的循环](../lab/fixtures/build.py#L55-L88)每轮 25 次私有调用。4,096 轮后还有两次尾部释放，另有 `peek`、`release`、空 `peek` 分别 7、1、2 次。[总计 102,412](../lab/records/final/p21/probes/L-C-dense-0-4096.json.gz) | 该循环每轮匹配一次，推算少 8,192 次。诊断总数包含计时窗口外的调用。计时只含 [churn](../lab/host/timed.go.txt#L172-L184) |
| P21 主矩阵的 L-C | [442 B 的 14 个点](../lab/records/final/p21/eligibility.csv#L1-L99)分别有 8 个点计 11 次，6 个点计 24,587 次。两轮一致 | **全部零命中**。[原件](../../loader/next/artifacts/p14/original.wat#L1-L13)的唯一 struct 字段不可变，修改的是数组元素。[602 B 产物导入表](../lab/records/final/p18/products/original.json#L12-L117)没有 `copy`、`set` |

这里数的是进到 [L 的 provider](../lab/host/lower/provider.go.txt#L172-L195) 的次数，含实际执行的 `env.phase`，不包括 guest 内部调用、栈增长、独立轮询等其他退出。**右列是保持原控制流和其余绑定不变的推算，未测耗时。** P21 另有 [512 次 trap](../lab/records/final/p21/eligibility.csv#L123-L128)，用的是 249 B 显式 rec，写入偏移随之改变，其[计时窗口](../lab/host/timed.go.txt#L193-L209)不含前后正常调用。

[主负载](../lab/bench.py#L15-L22)的成功路径能直接解释上面的 11 和 24,587。start 有 3 次导入，首次 `used(0)` 8 次。每对短操作的 [reserve](../../loader/next/artifacts/p14/original.wat#L99-L205) 16 次，[used](../../loader/next/artifacts/p14/original.wat#L61-L98) 8 次，[work](../../loader/next/artifacts/p14/original.wat#L14-L60) 0 次。故有 `3 + 8 + 1,024 × (16 + 8) = 24,587`。这只适用于[具体成功调用序列](../lab/host/timed.go.txt#L49-L97)，不能用于提前拒绝分支。整数循环没有新增此类回调。

只合并前三条读取的[相邻前缀](verify.py#L191-L206)，完整短操作进程有 `2 + 1,024 × (2 + 4) = 6,146` 处，三次导入变一次，推算总数为 12,295，未实现此版本。唯一实测的[完整访问链](#moonbit-业务访问链)还可合入数组操作，实测 6,149 次。

### 字段写入的候选契约（仅分析）

| 方案 | 跨界和根操作 | 选择条件与限制 |
|---|---|---|
| 保持现状 | 两次 `give(Lookup(h))`，一次 `set` 分别 `take` 两个副本。每个 operand 都有独立所有权 | 当前输入无该模式或成本不显著时，保留最简单的实现 |
| 合并调用，仍然拥有副本 | 一个新私有导入在 Go 内依原顺序执行两次 copy 和一次 set。保留三个原始位置、两次发号和清理，不变更 Wazevo。可单独隔离跨界成本 | 必须在每条原指令之间观察、取消或重入，或无法保留相应诊断时，不合并 |
| 合并调用，借用两个 local | 一个新的非消费型写入操作对两编号执行 `Lookup`，通过校验后写字段。保留原 local，不给临时 operand 发号 | 不能证明整个借用期内原编号有效，或要求逐次发号、错误前临时根轨迹完全一致时，保留拥有副本的路径 |
| 直接删除两个 copy，沿用旧 set | [旧 set](../lab/roots/roots.go#L132-L192)消费两个参数，可能删掉仍在使用的 local。同一非零编号第二次还会变成 stale | **排除**。结果恰为 42 也无法证明所有权正确 |

借用的候选规则只接受同一已验证基本块内**连续**的 `local.get(ref x) · local.get(ref y) · struct.set T f`。从[类型和栈验证](../lab/front/validate.go#L314-L330)确认接收者类型、可变引用字段和赋值关系。两个值只供这次写入，局部量在写入完成前不被覆盖、释放或转移。不跨分支入口、调用、可重入观察点或可改变所有权的操作。检查两次 local 读取时的票据有效性，保留原错误顺序，再按原 `set` 位置校验接收者非空、canonical 类型、字段可变性和值的可空性。两次借用都只读原编号。完成后只有字段边改变。失败走现有帧级清理。

- 同一个 local 被读两次时可能写自环。两个不同编号也能指向同一个对象。必须按对象身份检查，不可用编号相等代替。写入 null 要清旧边，不能清掉持有对象的 local。接收者为 null 时错误应定位到 `set` 本身，在本例的假想变体是 159，和真实 `unreachable` 的 167 不同。L 的该次异常日志只给出产物函数，167 来自源映射和 J 的 trap 记录。
- 两个取值间若覆盖了前一个 local，原有副本仍可存活，借号却可能已经失效。字面 `ref.null`、数值字段、控制流汇合、任意表达式均不属于这个窄规则，应在转换记录中标明保留原路径的理由。
- 有两个可见差异。空接收者加非空值时，旧路径在 `base()` 处先失败，值的临时副本可留到 Reset，借用路径不会产生该副本。另有[进程单调发号限制](../lab/roots/roots.go#L59-L98)，少发号会改变耗尽时刻。因此只可在有效编号、配额足够且不要求相同诊断轨迹的前提下讨论 guest 结果等价。
- 须采用新导入名和操作标识，更新 [ABI、清单与缓存键](../lab/front/emit.go#L11-L60)，[缓存命中也复核](../lab/front/bind.go#L50-L67)，源映射仍覆盖三条原指令。[旧绑定反例](../lab/host/lower/contracts.go.txt#L10-L60)只选择首对同签名导入，未来需定向用同签名的消费型 `set` 错绑新操作并确认零回调拒绝。漏根、同编号、别名、自环、空值、重入、覆盖、trap 和恢复也必须重验。**这里只讨论字段写入的候选规则。没有实施第二条优化。**

## 什么时候值得改 Wazevo

**保留官方 wazero** 有两种约束。若要求保持发行包和 API 不变，可在宿主之前转换，L-C 已证明这条路径适用于[受限子集](../lab/README.md#L21-L39)。若要求官方 `Runtime.CompileModule` 直接接收未改写的 WasmGC 字节，必须先扩展共享的解码与验证层。即便需要这个入口，也可以在内部仍用编号和 Go helper，暂不要求原生引用指令。

**值得评估的增量能力** 是让编译器在循环、别名、调用和异常边界跟踪引用活性，让无需离开 guest 的字段读写留在生成代码中，并在确需 Go 服务时安全地进入 Go。成立条件是必须沿用 wazero、对象图必须与 Go 同步共享、代表性负载在合并导入后仍因跨界达不到业务目标。单个 Go helper 内可以批处理更新，换一种对象表示也可能减少调用。没有这些约束时，“调用更少”不足以支持维护新的后端。

| 层 | 锁定版本能做什么 | 如果要直接操作 WasmGC 引用，最小新增责任 |
|---|---|---|
| 共享解码与验证 | [CompileModule](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/runtime.go#L229-L245) 先解码并验证。[rec 组](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/wasm/binary/section.go#L13-L62)已可识别，组内和普通成员仍走[要求函数类型 0x60 的解码器](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/wasm/binary/function.go#L12-L20)。本例偏移 11 是 struct 的 0x5f，按源码在进入 Wazevo 前就会拒绝 | 先支持所需递归堆类型、子类型与规范化、可空性、字段可变性及 GC 指令栈验证，保留原始位置。全量规范的数组、类型转换等另计。仅加后端指令无效 |
| 前端与 IR | [现有引用转换](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/frontend/frontend.go#L460-L483)映射到 I64。[SSA 类型](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/ssa/type.go#L5-L27)没有可追踪 Go 强根的语义。[externref](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/api/wasm.go#L95-L109) 也不提供 struct 布局与写入 | 保留有类型引用值或等价侧表，表达分配、取值、写入、清空、trap 顺序和副作用。确保跨分支合流、内联、寄存器分配和 spill 不会丢最后一份根或越过可能观察它的操作 |
| 存储与屏障 | 字节栈只适合传编号或机器值。[L 的类型化图](../lab/roots/roots.go#L14-L57)能让 Go 扫描。不能把存进 I64 的地址当作强根 | 分开维护可扫描引用槽与数值栈。定义值进入槽、跨调用保活、活性结束清空及全局持有。第一步可保留分配和写入的 Go 慢路径。若内联指针写入，需另证初始化、覆盖、删除屏障和版本契约 |
| 进入与退出 | [公开绑定](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/builder.go#L58-L78)允许通过 Go 模块函数操作宿主对象，不允许给 SSA 注册新的 GC 操作。Wazevo 运行在独立字节栈上，J 的桥以 Go 栈位置不变为前提 | 扩展调用上下文、根帧边界、栈增长与恢复协议。慢路径沿 W 自己的换栈出口进入 Go，处理重入、trap、取消、关闭和版本持有。保持显式轮询，不能直接移植 J 的汇编桥 |

若启用上述新语义，还须明确解释路径的等价实现或在选择引擎前明确拒绝，按新契约隔离缓存。J 可借鉴的是**分离根存储、显式描述活性和按需物化**。J 的具体寄存器、栈、屏障开关与返回协议需要单独维护。

**如何推翻暂缓建议。** 若业务必须保留 wazero，先用真实输入统计可融合与必须物化的访问比例，将原件到首次结果、稳定实例的调用、跨回调持有分别对照时延目标。若调用期间必须立即共享 Go 对象、无法批处理，且在改进 lowering 后仍能将未达标的主要成本定位到不可消除的边界时，再评估原生引用操作。如果瓶颈集中于准备阶段，优先评估产物复用和绑定开销。即使需要原生支持，也要解释其相对一次合并调用的增量收益。本轮没有原生 Wazevo 对照或业务时延硬指标。

## 采用 J 的边界与 G 的重启条件

1. **输入和部署。** [P15-J](../direct/README.md#L25-L40) 覆盖 442、472 B 的 MoonBit 输入及 247、249 B 的两种递归编码。J-C 原生执行需启用 `quickjs_jit` 且允许运行生成代码。纯解释按[源码](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_off.go#L1-L8)可不带此标签，历史 J-I 与 J-C 的对照使用同一带标签构建，未另测去标签部署。[编译配置](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/config.go#L140-L156)仍允许按平台或函数解释执行。部署要能区分解释、混合与原生，不能只检查配置名。测试用的内部探针也不是公共 API 承诺。
2. **调用契约。** 当前 `phase` 只传 i32。J 可以把对象作为[不透明引用交给宿主](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/values.go#L169-L181)，但[非空具名 struct 或 array 不能从宿主按该定义类型传回](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/values.go#L120-L145)。若应用依赖此往返，先更改边界或验证独立适配方案。现有 L 子集也未证明可替代任意跨模块 GC 引用 ABI。
3. **预算和可预测性。** [小对象探针](../direct/README.md#L113-L125)中 J-C 首次预取 8 × 48 B，383 B 拒绝、384 B 通过。J-I 在 383 B 下通过。[24 函数样例](../direct/README.md#L127-L139)在 4,096 B 代码预算下 25 次原生、34 次解释且有淘汰重编，256 B 下 59 次均解释。另有[零调用模块表](../residency/README.md#L41-L45)在第 54 份升至 33,264 B，超过 32 KiB。不能把 JIT 预算当进程硬上限。需要严格限额、立即卸载或特定取消时延时，必须先独立验收。
4. **选执行模式。** [P21 两轮](../lab/SERIES.md#L9-L39)中 J-I 的 runtime 首次结果在 14 点均领先 J-C。完整负载有 3 点支持 J-I、9 点支持 J-C、2 点未确认。J-C 对 L-C 的 14 点优势包含前端、宿主准备和执行，来自一个程序。[热调用的反例](../lab/SERIES.md#L142-L150)是 L-C 的 64 次热整数计算两轮都快于 J-C，而热短操作由 J-C 领先。若可以从同一源程序重编，W-C 仍是[可单独选择的线性部署方式](../REPORT.md#L32-L37)，两种编译目标与引擎同时变化。
5. **重启 G 的必要前提。** 若明确需要动态生成的帧直接参加 Go 的精确栈扫描、栈增长、回溯或无轮询调度，并且独立引用槽、受控回调与协作式轮询均不满足，才重新评估 G。届时仍要独立验证 [ABI、双向调用、闭包、跨帧 GC 与注册前拒绝](../README.md#L176-L204)，量化发布及常驻成本。已有锁副本问题、PIE 根因待验与缓存驻留未量化的状态均不变。J 依赖 Go 编译器生成宿主屏障，没有给出必须在运行期使用 `cmd/compile` 的需求。

## 复核方法

[verify.py](verify.py) 只读档案，不执行 guest 或计时。默认核对 [7 次 go test 的退出码](evidence/exits.txt)、实际命中的测试和两个构建日志，再核对 P15-J、P17–P21 的原始文件、部分调用序列和两轮 L-C 计数。它只解析选定 P18 产物映射范围内用到的普通指令，遇到不认识的指令会失败。[汇总](evidence/summary.txt)中的计数可逐行复算。另用 [run.py check](../run.py#L29-L49) 校验历史归档及 lab 单元测试，输出中 [P21 的进程数](evidence/p21-check.log.gz)来自档案。保留了 [P16 的整槽比较失败](../smoke/README.md#L70-L73)，Wazevo 的 i32 结果按低 32 位解码。

[环境和上游文件摘要](evidence/environment.txt)另附[开关测试源码摘要](evidence/barrier-source.txt)。归档的 7 次调用覆盖上游 **12 个不同的顶层测试**，含子测试共 27 个不同的通过项。首次 [开关测试](evidence/j-flag.jsonl) 的 go test 返回 0，外层命令却报告 1。单独复核时空命令加显式退出也能出现这个差异。去掉外层显式退出后[同一测试复跑](evidence/j-flag-confirm.jsonl)，内外均成功。两份记录均保留，重复项只算一次。JSON 时间戳保留原时区，环境时间用 UTC。

离线核对只需 Python 3 标准库、sha256sum 和仓库归档。从仓库根目录执行以下四条命令。

```sh
(cd experiments/wasmgc/p22/evidence && sha256sum -c SHA256SUMS)
(cd experiments/wasmgc/p22/records && sha256sum -c SHA256SUMS)
python3 -B experiments/wasmgc/p22/verify.py
python3 -B experiments/wasmgc/p22/fusion/run.py check
```

[原型驱动](fusion/run.py)以 P21 的 [build](../lab/build.py)、[control](../lab/control.py)、[业务校验](../lab/bench.py#L180-L242)、[配对汇总](../lab/bench.py#L395-L450) 和[方向判据](../lab/series.py#L30-L55)为基础。首次校准和未进入计时的记录在 [calibration](records/calibration/)。正式组单独存放。构建日志把执行器、模块缓存和临时工作区的绝对路径替换成变量。原始进程 JSON 均保留。

重做原型用 Linux/amd64、Go 1.27.5、Python 3.12、Node 24.22.3、GNU patch 与固定模块。使用下面的 Bash 命令，输出目录必须尚未创建。正式组包含校准后选定的 GC 窗口。短窗试跑数据单独保留，不混入正式结果。

```sh
out=$(mktemp -d)
python3 -B experiments/wasmgc/p22/fusion/run.py run "$out/p22"
python3 -B experiments/wasmgc/p22/fusion/run.py check "$out/p22"
```

以下单独重做上游定向测试、构建诊断与旧档案检查。本轮模块缓存已备齐，使用 `GOPROXY=off`。从仓库根目录用 Bash 执行。所有新输出放在临时目录，只比较测试身份、状态和可复算的结论，无需耗时或时间戳相同。

```bash
set -eu
export GOENV=off GOWORK=off GOTOOLCHAIN=local CGO_ENABLED=0 GOAMD64=v1 GOMAXPROCS=4
export GOFLAGS='' GOEXPERIMENT=''
unset QUICKJS_WASM_GCCHECK_CHILD GODEBUG GOGC
test "$(go env GOVERSION)" = go1.27.5
test "$(go env GOOS)/$(go env GOARCH)" = linux/amd64
W="$PWD/experiments/wasmgc"
B="$W/p22"
out=$(mktemp -d)
printf 'Output directory %s\n' "$out"

(cd "$B/evidence" && sha256sum -c SHA256SUMS)
gzip -dc "$B/evidence/p21-check.log.gz" | sed -n '76,82p;95,101p'
python3 -B "$B/verify.py" > "$out/summary.txt"
diff -u "$B/evidence/summary.txt" "$out/summary.txt"
python3 -B "$W/run.py" check > "$out/p21-check.log" 2>&1

(cd "$W/direct" && go mod download && go mod verify)
(cd "$W/lab/host/w" && go mod download && go mod verify)
J=$(cd "$W/direct" && go list -m -f '{{.Dir}}' github.com/go-quickjs/go-quickjs)
Z=$(cd "$W/lab/host/w" && go list -m -f '{{.Dir}}' github.com/tetratelabs/wazero)
cp -R "$J" "$out/j"
cp -R "$Z" "$out/w"
(cd "$out/j" && sed -n '13,19p' "$B/evidence/environment.txt" | sha256sum -c - && sha256sum -c "$B/evidence/barrier-source.txt")
(cd "$out/w" && sed -n '20,24p' "$B/evidence/environment.txt" | sha256sum -c -)
(cd "$W/direct" && go build -mod=readonly -trimpath -tags=quickjs_jit \
    -gcflags=github.com/go-quickjs/go-quickjs/internal/jit=-d=wb \
    github.com/go-quickjs/go-quickjs/internal/jit) > "$out/j-wb.log" 2>&1
(cd "$W/lab" && go build -mod=readonly -trimpath -gcflags=lab.local/wasmgc/roots=-d=wb ./roots) > "$out/l-wb.log" 2>&1

run_group() {
    name=$1
    module=$2
    shift 2
    rc=0
    (cd "$out/$module" && go test -mod=readonly -count=1 -timeout=180s -json "$@") \
        > "$out/$name.jsonl" 2> "$out/$name.stderr" || rc=$?
    printf '%s %s\n' "$name" "$rc" | tee -a "$out/exits.txt"
    test "$rc" -eq 0
}
run_group j-engine j -tags=quickjs_jit -run '^Test(JITGC|OptGC|JITGCUnderCollection|OptGCUnderCollection|JITDropKeepsFrames|JITDropKeepsInterleavedFrames|JITHostReentry)$' ./wasm/internal/engine
run_group j-api j -tags=quickjs_jit -run '^TestHostReentryIsBounded$' ./wasm
run_group w-lifetime w -run '^TestEngine_WasmModulesShareCompiledModule$' ./internal/engine/wazevo
run_group w-api w -run '^TestEngineCompiler$/^(recursive_entry|close_module_with_in-flight_calls)$' ./internal/integration_test/engine
run_group w-reload w -run '^TestEngineCompiler_hammer$/^close_import(ed|ing)_module_while_in_use$' ./internal/integration_test/engine
run_group j-flag j -tags=quickjs_jit -run '^TestWriteBarrierFlag$' ./internal/jit
run_group j-flag-confirm j -tags=quickjs_jit -run '^TestWriteBarrierFlag$' ./internal/jit
diff -qr "$J" "$out/j"
diff -qr "$Z" "$out/w"
python3 -B "$B/verify.py" "$out" > "$out/recheck.txt"
diff -u "$B/evidence/summary.txt" "$out/recheck.txt"
```
