# P23 · Go 宿主运行真实 MoonBit WasmGC

**结论。** 在锁定的 Linux/amd64、Go 1.27.5、可信模块和数值跨宿主接口下，直接接收 WasmGC 时，优先采用 go-quickjs 的 `wasm` 包（J）做集成验证。短任务保留解释模式 J-I，重复计算优先评估 J-C。可从源码重编时，保留官方 wazero 运行线性 Wasm（W-C）的部署对照。先暂停新增 lowering 规则、修改 Wazevo 和重启运行期 Go Compiler。若要求每个函数原生执行或已取消调用绝不能进入 guest，现有 J 不满足。

| 同一输入集的两次独立采集 | J-I | J-C | L-C | W-C |
|---|---|---|---|---|
| 七个原规模程序 | 7/7 | 7/7 | 1/7 | 7/7 |
| 七个 smoke 程序 | 7/7 | 7/7 | 1/7 | 7/7 |
| JSON 规则程序，18 份输入 | 18/18 | 18/18，混合执行 | 前端拒绝，未执行 | 18/18 |
| JSON 短求值，入口已取消，每轮 5 次 | 0/5 中断 | 0/5 中断 | 未执行 | 5/5 中断 |
| JSON 长求值，执行中取消，每轮 5 次 | 5/5 中断 | 5/5 中断 | 未执行 | 5/5 中断 |

W-C 使用同一源程序的另一份线性二进制。V8 在两种 target 下均完成全部输入。两次采集的单元格相同，表内保留每次的分母。七个程序中 `loop` 既没有 GC 类型也没有结果断言，只验证执行完成。其余六个原规模模块都含 GC 类型，J 两种模式均实际调用并通过上游断言。不能把七个程序的两种规模当作十四个独立应用。

[复现方法及输入版本](README.md) · [P22 复核](P22_REVIEW.md) · [首批原始记录](records/) · [重建后全部复跑](replica/) · [跨两次采集的判定](directions.csv)

## 真实覆盖和首个拒绝点

2026-12-27 UTC，在 [P22 提交](https://github.com/xowenx/wasm-go-jit/commit/c701bc75acfebae38df13606d1d1c6ca76cb41f8010da616dfebb90b5aebe896) 之上，使用 [J `2bbdfa8fe13f`](https://github.com/go-quickjs/go-quickjs/tree/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm) 与 [wazero v1.12.0](https://github.com/wazero/wazero/tree/2ab480b55fa408d6b35df97fe32a60d08bd6e201)。两次环境见[首批](records/environment.json)和[复跑](replica/environment.json)。运行时 P=4、CGO 关闭、GOAMD64=v1。第二次从已核对摘要的上游源码包重建，28 个二进制与[清单](corpus.sha256)逐字节一致。规则模块也独立重编。两个批次处于同一机器，不能代替跨平台验证。

- [原规模](records/full.jsonl)及 [smoke](records/smoke.jsonl) 均包含 FFT、fib、loop、quicksort、soli、takc、taku。FFT 用真实 sin 和 cos，保留宿主导入。V8 的[全部记录](records/preflight-v8.jsonl)按清单顺序排列，校验每份 digest。两种规模的 soli 使用同一棋盘。
- [L 前端](../lab/README.md#L27-L34) 在六个含 GC 类型的模块上均于原始字节偏移 `0x0c` 报 `packed field`，在规则程序上于 `0x0d` 报 `subtyping declarations`。两处都发生在进入 Wazevo 之前。清除第一处拒绝后还可能遇到其他不支持的语义。这一轮保留了拒绝，未绕过验证。
- [静态解码](records/scan.json)复现了 442 B 正对照的六个位置。七个外部原件中 0/7 具备 [P22 融合规则](../p22/fusion/path.patch#L22-L31)所需的类型前缀。该计数与 J 通过率独立。L-C 使用现有基线，没有将 P22 原型放入引擎。

## JSON 规则程序暴露了什么

[工作负载](rules/rules.mbt)由本轮编写，代表合成业务输入。WasmGC 为 67,128 B，线性版为 55,031 B。它在 guest 内解析外部 JSON、构造递归 Rule、遍历 Map 和数组、执行闭包、计算事件命中位图。覆盖嵌套条件、Unicode、空值、缺字段、无效 JSON、重复键、事件数上限、错误后恢复。期望值由[独立 Python 模型](oracle.py)计算。[V8 两种目标](records/rules-v8.jsonl)和 [Go 三种可执行配置](records/rules.jsonl)逐项一致。该程序没有测量跨语言传回非空具名引用。

**J-C 在此模块上发生了可重复的编译拒绝。** [直接读二进制](records/scan.json)可知 start 的函数索引为 181，evaluate 为 3。每次独立采集观察到以下结果。

| 观测 | 结果 | 限制 |
|---|---|---|
| 七个原规模 J-C [诊断进程](records/full-jit.jsonl) | 共 37 个从 Go 分派的入口，37 个 Native，0 个 Interpreter，0 个指令退出 | 不计 native 内部直接调用，不等于动态指令覆盖率 |
| [JSON 诊断](records/rules.jsonl) | 2,594 次分派中有 2,593 次 Native、1 次 Interpreter。唯一解释入口为 181。18 次 evaluate 均为 Native | push 占 2,413 次分派，不能拿入口比例估算 CPU 时间 |
| [单独记录拒绝](records/refusal.jsonl) | 3/3 为 `fn=181 reason=internal`，原始错误 `no general register to spill` | [额外诊断](observe.py)只输出已有错误，未改变分派与计时程序 |
| 两轮无分派探针的 JSON 计时 | 120/120 个 J-C 进程均报告 1 个内部拒绝及 1 个解释器函数 | 聚合计数只能佐证，函数定位来自单独诊断 |

锁定版 [allocG](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/stack.go#L112-L130) 在没有可选寄存器或可 spill 的栈值时 panic。[compileNative](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L929-L942) 将 panic 转为错误，[基线编译器](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L687-L698)将其归入 internal。这里定位到拒绝发生的位置。尚未查清是哪组生成指令造成这种状态。没有把内部失败算成原生成功。

另有 55 次 [ExitOp](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1433-L1446)，其中 45 次记在 evaluate 的入口下。它们是进入 Go 处理特定操作的退出，与解释分派及 `ExitInstr` 分开。原规模 FFT 也有 3,145,591 次 ExitCall。只看 Native 不能证明没有跨界。未按单个原因拆分耗时。

## 性能与适用窗口

[计时约定](PLAN.md)在单次兼容性试跑后、配对采集前确定。两次采集各含两轮，每轮每个负载和对照取 30 对新进程，AB、BA 各 15 对。共 3,840 个配对计时进程。每轮每种顺序要求配对差中位数同向且至少胜 8 对。只有两次独立采集都满足才报告领先，未将进程混池。此处按重复性报告方向，没有计算置信区间。[首批统计](records/paired.csv) · [复跑统计](replica/paired.csv) · [跨采集判定](directions.csv)

首次窗口从 runtime 就绪、接收字节至完成一次任务，包含编译、宿主绑定、实例化、start 和业务，排除进程启动与磁盘读取。复用窗口取同一实例随后四次任务的平均值，可能仍包含分层编译。主计时关闭 CloseOnContextDone，不可用于预测开启取消检查后的成本。

| 七个 smoke 加一份规则程序 | J-C 较快 | 对照较快 | 未定 |
|---|---|---|---|
| 首次，J-I 对照 | 6 | 2，FFT、规则 | 0 |
| 复用，J-I 对照 | 6 | 0 | 1，FFT |
| 首次，W-C 对照 | 3，FFT、taku、规则 | 3，fib、soli、takc | 2，loop、quicksort |
| 复用，W-C 对照 | 1，taku | 5，FFT、fib、quicksort、takc、规则 | 1，loop |

复用只统计七个可重复调用的程序。30 项比较中有 26 项跨采集一致。FFT 复用时首次采集由 J-C 领先 J-I，重建后方向反转，保留未定。其余三项未定均是第一批未满足顺序判据。

### JSON 任务每批 18 份文档

表内为四轮各自 p50 的最小值至最大值，单位 ms。每种对照分别与 J-C 直接配对，故两组 J-C 数字略有差异。

| 窗口 | J-C | 对照 | 方向 |
|---|---:|---:|---|
| 首次，同一 WasmGC | 5.59–6.07 | J-I 4.45–4.78 | J-I |
| 复用，同一 WasmGC | 1.18–1.23 | J-I 2.14–2.21 | J-C |
| 首次，同源线性对照 | 5.54–6.25 | W-C 16.89–17.98 | J-C |
| 复用，同源线性对照 | 1.20–1.27 | W-C 0.37–0.46 | W-C |

每批含 18 次 reset、2,413 次逐 Unicode 码点 push 和 18 次 evaluate。结果包含宿主跨界、解析、构建对象图和规则求值，未单独测出哪一步导致差距。W-C 同时改变 target 和引擎，不能把收益全归给线性内存。未测批量输入 ABI，不能把上述比值推广到生产服务。

### 原规模

每个程序按三种模式轮换，各三次新进程，两次独立采集共 126 个进程。表列首批与复跑各自的中位数，单位 ms。范围见[首批](records/large.csv)和[复跑](replica/large.csv)。这些观测不参与上面的稳定性判定。

| 程序 | J-I | J-C | W-C |
|---|---:|---:|---:|
| fft | 2,723.1 / 2,885.6 | 2,235.6 / 2,258.3 | 1,124.2 / 1,190.6 |
| fib | 10,132.3 / 10,259.9 | 344.4 / 349.6 | 943.0 / 897.9 |
| loop | 3,790.6 / 3,824.4 | 395.4 / 392.8 | 591.7 / 585.5 |
| quicksort | 1,862.2 / 1,869.7 | 630.7 / 590.5 | 537.9 / 485.1 |
| soli | 165.2 / 163.3 | 39.1 / 39.2 | 18.0 / 15.1 |
| takc | 3,733.9 / 3,760.8 | 253.5 / 259.8 | 280.4 / 269.2 |
| taku | 7,845.4 / 8,386.6 | 4,184.1 / 4,146.4 | 7,073.5 / 7,110.4 |

## 调度、资源与状态

- **取消。** [首测](records/cancel.jsonl)和[追加四次](records/cancel-check.jsonl)都使用 `WithCloseOnContextDone(true)`。JSON 先传入首份文档，再将已经取消的 context 传给 `evaluate(1)`。J-I 和 J-C 每次都返回 17，实例仍打开。W-C 每次中断并关闭。长求值使用 `evaluate(1000000)`，约 20 ms 后请求取消。三种配置均在调用窗口中请求、收到取消错误并关闭，重建后求值得到 17。原规模 loop 的四种配置在两类测试中均报告取消。L-C 无法加载规则模块。结果在[复跑](replica/cancel-check.jsonl)中重现。样本量不支持延迟上界。
- **原因边界。** 锁定版 J 由 [exec](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L448-L460) 周期性检查 context。预取消的长调用最终退出不证明 guest 从未开始。严格禁止已取消任务入场时，应在宿主调用前检查 context，对检查后的竞态和外部副作用另订契约。
- **堆与回收。** [独立进程](records/profile.jsonl)和[复跑](replica/profile.jsonl)对同一实例执行五次，使用 `active − loaded` 的 Go TotalAlloc 和 NumGC。两次 J-C 的 smoke taku 累计约 29.3 MiB、9 次 GC，规则任务约 2.68 MiB、1 次 GC。J-I 的规则任务约 1.81 MiB、0 次 GC。W-C 规则任务约 0.22 MiB、0 次 GC，线性内存内的 guest 分配不逐项计入 Go TotalAlloc。规则任务的 J-C 关闭并强制两次 GC 后，RSS 仍比建立 runtime 前高约 6.3 MiB。样本包含宿主、编译、池和运行时的影响，未证明内存泄漏、硬预算或同步卸载。
- **一次性状态。** [soli 源码](https://github.com/moonbitlang/benchmark/blob/6327bf882f1ca060e236727cd96b80e7f42627f2/soli/soli.mbt#L45-L72)求解成功会在递归返回时保留棋盘变化。[V8](records/soli-v8.jsonl)两种目标均为首次完成、同实例第二次 unreachable、新实例恢复。[Go 对照](records/soli-repeat.jsonl)亦为单次通过、二次调用失败、全新进程单次通过。保留 profile 失败，未改源码、未把重建开销当复用，也未将其归为 J 独有故障。

## 技术决策

1. 必须直接接收 WasmGC 时继续使用 J 做集成验证，允许明确记录的混合执行。若首要目标是首次响应，先按实际工作量比较 J-I 和 J-C。四轮 JSON 结果支持两种模式分别用于短任务和复用实例，未证明自动切换划算。
2. 可从 MoonBit 源码重编且实例高频复用时，同时保留 W-C。当前 L-C 的首个阻塞点在转换前端。除非有必须保留 wazero 且直接接收 WasmGC 的硬约束，否则先不扩展它。此次没有新增必须依赖 Go 原生 guest 帧的要求。
3. 若要求严格取消，下一步优先验证调用入口和副作用契约。若要求不允许任何解释执行，将规则模块的 start 拒绝作为独立可复现样例交给编译器维护者评估。本轮没有修改引擎行为，未验证其他 Go 版本、架构或不受信代码。
