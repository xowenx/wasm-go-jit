# P15-J · go-quickjs 直接运行 WasmGC

**四份主输入均通过。** 在本次 Linux/amd64 测试中，J-C 默认预算下实际进入了各关键函数的原生代码。J-I 的同输入解释路径结果一致。两组都能保活引用并在脱根后回收环，均有返回宿主后仍含指针的缓冲槽。若要求返回时所有物理槽立即清空，或以引擎的两个预算限制进程内存，这两项要求都未满足。

**两个可独立复现的边界。** [64 B 单次分配](fixtures/small.wat) 只构造一个计费 48 B 的对象。对象预算为 383 B 时 J-I 返回 42，J-C 首次调用即报 `wasm: memory limit exceeded`。单独把 JIT 预算设为 256 B，J-C 在第一次调用前已给模块表记账 496 B，随后退回解释。建议直接接收这些 WasmGC 输入时保留 J-C，按工作量验证入口、给预取与元数据留余量，另行约束进程和模块集。严格根清理或小配额场景应带着上述反例对照 L。这里不做速度排名。

## 复跑与证据

仓库根执行，使用尚未存在的绝对输出目录。第一条只复跑本目录，第二条另含调度和多模块驻留。最后三行离线复核归档。

```sh
python3 -B experiments/wasmgc/direct/run.py --out /tmp/p15-j-direct
python3 -B experiments/wasmgc/run.py p15j --out /tmp/p15-j
cd experiments/wasmgc/direct
python3 -B test_results.py
python3 -B results.py records --out /tmp/p15-j-check
```

- [运行环境](records/environment.json) 记录任务起点、执行时 HEAD 与 UTC 时间。[源码摘要](records/build/source.json) 标识当时工作树中的实验代码。Go 1.27.5、Linux/amd64、GOAMD64=v1、CGO_ENABLED=0，Python 3.12.14、Node.js 24.22.3、V8 13.6、strace 6.13。darwin/arm64 未测。首次复跑需可获取 [go.mod](go.mod) 与 [go.sum](go.sum) 锁定的依赖，本次在已填充的模块缓存上以 `GOPROXY=off` 执行。
- [模块来源](records/build/module.info) 为 [go-quickjs 2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454](https://github.com/go-quickjs/go-quickjs/tree/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm)。[驱动](run.py) 核对模块版本与校验和，执行 verify、tidy -diff、vet，核对 [go version -m -json](records/build/plain.version.json)。隔离模块路径供访问内部计数器，业务经 [Go 公开 API](main.go) 调用。
- [输入清单](records/inputs.json) 给出字节数、SHA-256 和模型摘要。复用 [P15-I 的输入构造与校验](../interpreter/run.py)，在临时树中运行 P14 生成器副本。另将 [4 份 WAT](fixtures/) 用 [固定版本的解析器](cmd/fixtures/main.go) 重新编码并逐字节核对。业务、nodes、额外输入分别有 [V8 记录](records/v8/)。
- [命令及退出状态](records/commands.jsonl) 区分构建、V8、上游测试和各次宿主进程。两模式共用一份 `-tags=quickjs_jit` 的 [plain 宿主](records/build/plain.json)，另共用一份 [diag 宿主](records/build/diag.version.json) 重做同样的实验。每次新进程，显式 `NewRuntimeConfigInterpreter` 或 `NewRuntimeConfigCompiler`，运行 guest 的 PATH 为 `/nonexistent`，外部超时 45 s。两份 [依赖图](records/build/) 无 plugin、runtime/cgo、cmd/compile 或 cmd/link。四个主输入 × 两种模式 × 两个构建的 [16 份进程追踪](records/trace/) 只见宿主 exec 和线程创建，未见另外的编译、链接进程。其他运行没有逐进程做 strace。
- 本次 76 次宿主运行，542 个快照，1,051 行分派记录。[runs.csv](records/runs.csv) 按输入、模式和构建索引 [原始 JSONL](records/raw/)，[stages.csv](records/stages.csv) 保存累计 JITStats 和可得的预算使用量，[dispatch.csv](records/dispatch.csv) 按阶段与函数记录累计入口，[details.csv](records/details.csv) 摘取错误、保活及释放事件。计时字段单位为 ns，内存为 B。空白表示未采集，空拒绝表为 null。[failures.json](records/failures.json) 只计非预期驱动失败，已触发的拒绝与资源边界单列在 runs.csv。

## 主输入和首个差异

[模型](../../loader/next/p14/cases.py) 与 [双实例宿主](business.go) 按 0 起算的序号交错调用。表中分派含 start、首调用、额外读写和重建。J-I 一列为解释分派次数，J-C 一列为常规原生入口命中次数。数字来自独立诊断构建。plain 的结果和函数体计数分别复核，入口证据标为 `counters-only`。

| 输入 | 每种模式、每个构建的语义检查 | J-I | J-C | 结果 |
| --- | --- | ---: | ---: | --- |
| [442 B](../../loader/next/artifacts/p14/original.wasm) | 1,602 次，双实例 32 格，关闭与重建 | 1,896 | 1,896 | 通过，无 trap_access |
| [472 B](../../loader/next/artifacts/p14/trap.wasm) | 同上，外加两次 bounds trap、恢复 | 2,094 | 2,094 | 通过 |
| [247 B 隐式 rec](../../shadow-stack/nodes.wasm) | 514 次 probe，512 次 unreachable | 514 | 514 | 通过 |
| [249 B 显式 rec](../interpreter/run.py) | 同序列 | 514 | 514 | 通过 |

- 普通调用有 1,050 次 used、522 次 reserve、30 次 work。超出可用额度返回 −1 共 147 次，非法参数返回 −2 共 258 次。J-C 从 CompileModule、双实例 start、首次 used、首次 reserve、首次 work 到模型结束，Compiled 依次为 0、1、2、3、4、4。派生件在右实例首次 `trap_access(32)` 才增加至 5。J-I 的 Interpreted 按同样阶段增加，JITAvailable 两组均为 true。此处重现了 [P14](../../loader/next/artifacts/p14/engines.log) 的 4 与 5。
- 派生件右实例越界序号 0、1，索引 32、−1，均为 `*wasm.RuntimeError: array element access out of bounds`，函数 3、原始偏移 351。校验出错字节为 array.get。每次 trap 后读双方全部单元并对右侧写后再读。左侧关闭后同名重建先核验全零，再写 7，右侧保持原值。诊断中每侧的 global 各达一个 struct 和一个长度 32 的 array，跨 GC 保活，身份互斥。关闭并丢弃左侧实例引用后，它的两个弱引用均失效，右侧两对象仍活，runtime 与 CompiledModule 仍供重用。
- [故意错误的模型](records/raw/diag-J-C-wrong.jsonl.gz) 只改变第 0 项期望。442 B、实例 0、调用 0、`used(-1)` 触发 `want -1, got -2`。四个组合均以状态 1 退出，诊断记录函数 1 的 body 起点 160，含 locals。此处为值不符，无 trap 指令偏移。未修改输入或正向模型。
- [失败初始化](fixtures/startfail.wat) 连续两次同名实例化都在 start 写入 global 后触发 unreachable，偏移 46。均未发布实例，原 global 的对象值 42 经弱引用观测可回收。所有 trap 的函数与原始偏移由 RuntimeError.Frames 获取，再核对输入 opcode。

## 原生入口、混合执行与优化

[instrument.py](instrument.py) 将锁定源码复制到临时目录，生成局部 modfile、Go overlay 和 [覆盖文件摘要](records/build/overlay.json)。不写上游或模块缓存，不改默认阈值。每个进程只测一个 guest 模块，按函数索引累计。

1. 在 [call.go 分派](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/call.go#L17-L50) 计 Dispatch，在真正调用 interpret 的路径计 Interpreter。J-I 采用寄存器解释器，amd64 默认可用[预编译 handler](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/native.go#L54-L59)，动态 JIT 命中为零。
2. [入口检查已淘汰](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1226-L1235) 只记 DroppedBefore。只有 [EnterAt 实际返回](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1303-L1335) 才计首次原生入口 Native、从解释循环转入的 OSR、或退出到 Go 后重入的 Resumed，并记录退出原因。OptNative 为 Native 的子集。本次未遇到入口检查与淘汰之间的竞争，该分支的记账由[反例测试](test_results.py)核对。
3. [汇总校验](results.py) 要求每个函数 Dispatch = Interpreter + Native，OSR ≤ Interpreter，退出总数 = Native + OSR + Resumed，OSR 与引擎计数相等，指令退出有无相符。缺失证据时报错并标 unknown。诊断记录只覆盖从 Go 分派的入口，同一原生层内的直连和内联没有独立计数。nodes 表中只合计导出的 probe，内部 burn 另列。释放、分配、poll 和 host callback 仍会进入 Go。诊断有额外开销，优化命中、调度和 GC 数字只描述这次观测。

四个默认输入没有观察到 JIT 编译拒绝、OSR 或指令解释退出。独立正对照都复用 442 B。

| 控制条件 | 实际路径 | 判定 |
| --- | --- | --- |
| [WASM_JIT=osr](records/raw/diag-J-C-osr.jsonl.gz) | work(4096,57) 从解释入口执行，循环转入原生一次 | mixed-OSR |
| [WASM_JIT_EXITS=all](records/raw/diag-J-C-exits.jsonl.gz) | 全部 1,896 次分派进入原生，Interpreted=0，InstrExits=74，实际 ExitInstr 1,414,450 次，模型仍通过 | mixed |
| [GOMAXPROCS=1](records/raw/diag-J-C-tiers.jsonl.gz) | work 调用 256 次，136 次从优化层进入 | native |
| [同为单 P，代码预算 4,096 B](records/raw/diag-J-C-tiers-limit.jsonl.gz) | OptRefused 中 budget=2，256 次 work 均进入 baseline JIT | native |

第二行的差异来自 [instrExit](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_instr.go#L30-L58) 只在首次建立 (at, base, rbase) 对应的解释代码时增计数。逐次退出则见 [P15Count.Instr](diagnostic/dispatch.go.txt)。同理，Compiled、Interpreted 是准备函数体的次数，热调用和重编译应分别观察。

其他独立诊断宿主可复用下列分派探针。宿主模块需能访问 wasm/internal/engine，且依赖锁与本目录相同。在该宿主模块目录执行，SRC 为本目录绝对路径，新临时目录放在 GOMODCACHE 之外。单线程 guest 的根与预算探针由本目录驱动另行启用。

```sh
probe=$(mktemp -d)
quick=$(go list -mod=readonly -m -f '{{.Dir}}' github.com/go-quickjs/go-quickjs)
python3 -B "$SRC/instrument.py" "$quick" "$probe/trace" --modfile "$PWD/go.mod"
CGO_ENABLED=0 go build -mod=readonly -modfile="$probe/trace/diag.mod" \
  -overlay="$probe/trace/overlay.json" -tags=quickjs_jit,p15trace -o "$probe/host" .
```

宿主在各阶段调用 `engine.P15Trace()`，取回一份计数副本。复用多个不同模块时函数索引会重叠，需分进程或隔离观察窗口。P21 应对每一份工作量重新验模式。正式计时去掉 overlay、诊断代码、日志和进程追踪。

## 根与回收

### nodes 的存活、异常退出和复用

[节点宿主](nodes.go) 在同一实例依次执行一次 `probe(4096,0)`、512 次 `probe(5,1)`、再一次 `probe(4096,0)`。正常均返回 42，phase 顺序 1–6，hash 由 123 到 1295462523，再到 −1100062597，与独立 i32 递推和 [V8](records/v8/nodes.log) 一致。调用 1–512 每次都在函数 2 报 unreachable，隐式编码偏移 167，显式偏移 169。均未触发 phase，hash 未变。同名重建后 hash 为 123。

[根快照](diagnostic/roots.go.txt) 在进入 host 回调前、归还 exec 前分别记录 visitFrames 枚举的非空逻辑槽、整个 rchunks 中指向对象的槽及目标编号。通过已有 Go 指针建立 `weak.Pointer[byte]`，只保存弱引用、边编号、字段与长度。跟踪 exec 的弱身份以识别池复用，预取池未取用数量另记为 unused_pool。[生存期检查](observe.go) 每轮强制 GC 后计弱引用，最多观察 12 轮。未归零时明确报未证实，不能据此断言永久泄漏。

- phase 1–4 在 [WAT](../../shadow-stack/nodes.wat) 先后清空不同局部根后，17 与 25 两对象身份保持，双向边存在，跨 GC 仍有效。J-I 看到 1 个非空槽，J-C 看到 2 个。phase 5–6 已清空源码中的两个局部根，两组仍有 1 个非空槽，均可到达两对象。
- 正常退出逻辑槽归零，底层剩 1 个指针。首次 trap 后逻辑槽同样归零，J-I 底层有 2 个指针，J-C 有 4 个指针，目标序列分别为 [0,1] 和 [0,1,0,1]。均指向两个对象。强制一次 GC 后两对象仍活。
- [隐式 J-I](records/raw/diag-J-I-nodes.jsonl.gz)、[显式 J-I](records/raw/diag-J-I-explicit.jsonl.gz)、[隐式 J-C](records/raw/diag-J-C-nodes.jsonl.gz)、[显式 J-C](records/raw/diag-J-C-explicit.jsonl.gz) 每组均记录 512 个不同环，所有 trap 返回时逻辑槽为 0，物理槽峰值分别为 2、2、4、4。连续 trap 结束、首次和第二次强制 GC 后仍有效的弱引用均为 1,024 → 2 → 0，实例此时尚未关闭。正常返回后前两次 GC 为 2 → 0。

[exec 归还路径](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L310-L335) 重置逻辑游标并放回池，未逐个清空底层引用。观察结果与 [sync.Pool 的跨 GC 缓存](https://github.com/golang/go/blob/go1.27.5/src/sync/pool.go#L258-L282) 一致。自动 GC 与池复用会影响数字。首次强制 GC 之前弱引用仍有效不能说明所有对象均被强根持有，两轮才失效也不构成固定回收期限。弱引用失效提供对象级回收证据，不能推出 RSS 下降或 Close 同步释放。

### 上游屏障检查与仓库长调用

[上游原始日志](records/upstream/tests.log) 来自固定源码的临时副本，未应用 overlay。测试命令与 [计划](../README.md) 相同。三项都通过，无跳过。

| 测试 | 覆盖 |
| --- | --- |
| TestJITReferences | 引用路径的行为与原生执行检查 |
| TestJITSameWorkWhileMarking | refs、gc 各测 baseline 与优化层，强制屏障或扰动寄存器共 8 项 |
| TestJITReferencesUnderCollection | 真实并发 GC 及 gccheckmark 子进程，另用[独立复跑的追踪](records/upstream/child.strace)核对环境和子进程状态 |

[上游检查](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_refs_test.go#L167-L312) 的强制屏障组不能证明实际发生并发回收。gccheckmark 的结果不用于判断抢占。

[294 B dense](../lab/fixtures/dense.wasm) 无导入。[生成器](../lab/fixtures/build.py) 每轮构造 A、B，双向连接并逐边核对身份，覆盖 global 后清空局部引用。[长调用](dense.go) 预热左右实例各一个环，再由左侧执行 `churn(500000,23)`。返回 914896832，累计分配 1,000,002，尾环和 1,000,045。右侧仍为 1,803。独立 [V8 校验](reference.mjs) 逐轮累加。

同一时钟记录 Call 开始与返回，另一 goroutine 循环调用 runtime.GC。下表只计请求和完成都严格落在这次 Call 内的窗口。完整时间戳在原始 overlap 事件中，diag 的完成时间包含一次对预热环弱引用的查询。

| 配置 | plain J-I | plain J-C | diag J-I | diag J-C |
| --- | ---: | ---: | ---: | ---: |
| 默认 GOGC | 171 | 206 | 117 | 93 |
| GOGC=10 | 318 | 434 | 108 | 216 |

四个诊断窗口均在本次 Call 返回前看到预热环两个弱引用失效。最终环和右侧环的身份与内容另验。故意将最终环的一个节点强留在宿主槽中，guest 调用 release 后 global 根数为 0，三轮 GC 后该环仍活 2 个。移除宿主槽再 GC 即均失效，另一实例仍活。清空后 nullread 在函数 4、偏移 289 报 `dereferencing a null pointer`，随后新一轮分配与读取成功。调用内的窗口证明 GC 可以推进，无法定位某次原生存储恰好与标记并发，也不能由完成次数比较引擎速度。

## 两项预算与故障恢复

[公开配置](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/config.go#L44-L83) 默认对象不限，JIT 64 MiB。[宿主](main.go) 禁止同时设置非零对象与代码预算。[压力实验](budget.go) 先按默认值运行，再单独改变一项。每组重新创建 runtime 和实例。诊断中的 Used 是对象等预算用量，Held 是代码预算记账，Mapped 是代码 arena 映射空间，三者不能相加推算 RSS。

### WithMemoryLimit

| 输入和预算 | J-I | J-C | 结果 |
| --- | --- | --- | --- |
| [objects 261 B](fixtures/objects.wat)，默认 | 脱根、保留各 100,000 次 | 同左 | 通过 |
| objects，65,536 B | 保留 1,365 个，Used 65,520，拒绝 48 | 保留 1,240 个，Used 59,520，拒绝 6,144 | 脱根成功，保留明确拒绝，可恢复 |
| [small 64 B](fixtures/small.wat)，默认 | 42 | 42 | 通过 |
| small，383 B | 42，Used 48 | 拒绝 384，Used 0 | J-C 明确拒绝，实例未关闭 |
| small，384 B | 42，Used 384 | 42，Used 384 | 通过 |

objects 的第 0 次 `fill(100000,0)` 不保留链，第 1 次 `fill(100000,1)` 在压力组均返回 `wasm: memory limit exceeded`，由 errors.Is 确认 wasm.ErrMemoryLimit。已完成的更新仍可见。遍历整条链核对序号后 release，同实例重新脱根 100,000 次并保留 3 项，均通过。[J-C 的拒绝](records/raw/diag-J-C-objects-limit.jsonl.gz) 位于函数 0 的 struct.new，偏移 99，下一批 128 × 48 B。[J-I](records/raw/diag-J-I-objects-limit.jsonl.gz) 收到相同错误，未从错误本身获得指令位置。

[最小拒绝](records/raw/diag-J-C-small-383.jsonl.gz) 在 small 实例调用 0、函数 0 one 的 struct.new，偏移 43。该错误没有 RuntimeError 栈，位置由 JIT 分配退出时的 at 记录。J-C [分配路径](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_gc.go#L289-L327) 经[预取池整批扣费](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/gcpool.go#L146-L175)，首批 8 × 48 B，超过 383 B。J-I [试填池](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/native_gc.go#L107-L124) 失败后可[逐个扣费](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/reg_gc.go#L398-L407)，与 [Used=48](records/raw/diag-J-I-small-383.jsonl.gz) 一致。该配置对线性内存和表按量计费，GC 对象采用估算及超限重计，预取和活对象数都影响可用容量。

### WithJITMemoryLimit

[cold 449 B](fixtures/cold.wat) 有 24 个独立函数。逐一调用后，在两个冷却窗口各以 32 ms 间隔调用 f0 五次，窗口末再调用一次。先重试 f23，再按顺序重访 f1–f22。总计 59 次，均验证结果。J-I 在三档均解释 59 次，没有动态编译。下表为 J-C 诊断实测。

| 代码预算 | 原生 / 解释分派 | Compiled / Interpreted | Dropped | 判定 |
| --- | ---: | ---: | ---: | --- |
| [默认](records/raw/diag-J-C-cold.jsonl.gz) | 59 / 0 | 24 / 0 | 0 | 原生 |
| [4,096 B](records/raw/diag-J-C-cold-4096.jsonl.gz) | 25 / 34 | 9 / 18 | 2 | 混合，淘汰与重编译 |
| [256 B](records/raw/diag-J-C-cold-256.jsonl.gz) | 0 / 59 | 0 / 24 | 0 | 解释回退，严格配额失败 |

4,096 B 组首轮 7 个函数编译成功、17 次拒绝。f0 一直驻留，重试 f23 时由解释转原生，f1 被淘汰。重访 f1 将其重编译，f2 被淘汰。分别在 pressure、retry-f23、revisit 读取驻留索引与分派。Held 均为 3,936 B，其中 Code 1,344、Records 1,176、Tables 1,416。Mapped 仍为 262,144 B。未据淘汰推断解映射。未观察到 DroppedReplaced 增长。

256 B 组第一次调用前的 Held 已达 1,416 B，全部来自 Tables。[只含一个函数的 small](records/raw/diag-J-C-small-jit.jsonl.gz) 即达 496 B，随后因预算拒绝编译，解释返回 42。[joinBudget](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L131-L151) 将模块表纳入 [charge](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jitbudget.go#L51-L65)，该路径允许超过限额。解释回退能保持结果，无法保证 Held ≤ Limit。另见 [64 模块仅编译的 tables 组](../residency/records/extended/runs.csv)，32,768 B 限额下 Held 39,424 B，Compiled 和 Interpreted 仍为 0。

## 调度、取消与驻留

- [独立调度记录](../lab/records/sched-direct/summary.csv) 中 J-I 与 J-C、P=1 与 4、work 与 churn、WithCloseOnContextDone 关与开，共 16 组。每组两次 GC 请求和完成均在调用内，两次中途取消均能中断执行，无外部超时。[较短的单 P 预试](../lab/records/pilot/gc.jsonl) 中 J-C 的 100,000 轮 churn 有一次 GC 请求在调用内、完成在调用外。正式调度组的 J-C 使用 384,000 轮，不能保证更短的操作也有完成窗口。预取消时关闭开关返回 context 错误且能换 context 复用，开启时返回退出错误，实例关闭后重建。各组取消延迟见表中 cancel_us_p50，每组只有两次，不估计尾部。引擎有[回边和调用轮询](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L450-L461)，不能从这些结果断言无需轮询的异步抢占。
- [多模块记录](../residency/records/basic/runs.csv) 的 12 次加载中，J-C 复用同一 CompiledModule 或命中缓存均编译 4 个函数体，同字节无缓存重编及不同模块均为 48。distinct 组匿名可执行映射增量 98,304 B，依次关闭后保留宿主引用并 GC，仍为 98,304 B。丢弃引用并 GC 后回到 0。cached-distinct 组释放宿主引用后仍由缓存持有，释放缓存引用并 GC 后才回到 0。J-I 未见新增匿名可执行映射。[CompiledModule.Close](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/compiled.go#L133-L136) 直接返回 nil，不能作为回收完成信号。

结论限于本提交、平台、可信输入和观察窗口。持续加载不同模块应限制缓存与强引用，独立监测进程和可执行映射，不能依赖 JIT 配额单独兜底。这里没有验证一般 WasmGC 覆盖范围、所有可能的并发时序、其他操作系统，或 G 支线要求的动态原生 Go 帧与 GC 协议。
