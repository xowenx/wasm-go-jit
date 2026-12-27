# WasmGC P15-J 至 P21 · 实测与选型

**需要直接接收当前 WasmGC 时，优先保留 go-quickjs。** J-I 的首次结果成本较低。整数计算量足够大时，J-C 能收回编译成本。允许同源重编且长期复用时，Wazevo 的短操作有明确优势。确需可检查的引用所有权，或需让普通 Wasm 后端接收这批原件时，选共享 lowering 加 L-C。L-Q 有部分热路径收益，但准备和驻留代价高，不建议作为不断加载不同模块的默认后端。

2026-12-27 UTC。实验始于 [f5fe28dd](https://github.com/xowenx/wasm-go-jit/commit/f5fe28dd422008bf2a535fdd05d874750181c35a51c9414bbe202f2c4a8a5e29)。[任务书](AGENT_PROMPT.md)和[原计划](README.md)原样保留。结果限 Linux/amd64、Go 1.27.5、CGO 关闭、指定版本和这些可信输入。darwin/arm64 未测。未启动 G，未变更 Loader、历史记录、GoEngine 默认行为或 main。

## 交付导航

| 阶段 | 结论与失效条件 | 原始证据和实现 |
|---|---|---|
| P15-I | 两条入口复跑。显式 rec 可恢复，隐式被拒，陷阱根有延迟清扫 | [常规](lab/records/i-default.log) · [V8、追踪和压力](lab/records/i-stress.log) |
| P15-J | 两模式四个主输入均通过。J-C 有真实原生入口证据，低预算可混合或完全回退。物理槽可能延迟清理 | [报告](direct/README.md) · [76 个进程](direct/records/runs.csv) · [分派](direct/records/dispatch.csv) |
| P16 | W-C 两种内存配置通过。三个 L 后端通过旧夹具、签名、同签名错绑和重入对照。直接把 GC 原件送到 jit/wasm 明确拒绝 | [报告](smoke/README.md) · [28 个进程](smoke/records/results.csv) · [差异表](smoke/records/differences.csv) |
| P17 | 87 项分类与预期一致，合法未支持输入单列 | [类型与控制流](lab/README.md) · [分类表](lab/records/final/p17/acceptance.csv) |
| P18 | 23 份产物，三后端共 72 个进程，456 次错误绑定均在回调前拒绝 | [产物与源映射](lab/records/final/p18/products/) · [绑定](lab/records/final/p18/bindings.csv) |
| P19 | 68 通过、1 失败。L-Q 预取消短调用仍执行。取消确实生效时，三组临时根归零，均能在显式关闭后重建 | [根检查](lab/records/final/p19/roots.csv) · [事件](lab/records/final/p19/events.jsonl) |
| P20 | 普通和诊断各一轮，190 通过、4 明确拒绝。额外入口取消 43 通过、20 失败。调度结果分开评价 | [差分](lab/records/final/p20/comparison.csv) · [首差](lab/records/final/p20/differences.json) · [调度](lab/records/final/schedule/summary.csv) · [短调用](lab/records/final/short/results.csv) |
| P21 | 两轮各 6,480 个独立计时进程，另各有 127 份执行证据。每个有效配对每点每轮 30 对，两序各 15 对 | [逐点对照](lab/SERIES.md) · [首轮](lab/records/final/p21/) · [复跑](lab/records/replication/p21/) |
| 驻留 | 200 个独立进程、5,759 个快照，另有 1 个预期拒绝。L-Q 同键并发可重复 Link | [报告与曲线](residency/README.md) · [基础](residency/records/basic/) · [扩展](residency/records/extended/) · [无引擎插桩](residency/records/plain/) |

## 怎样选择

### 1. 必须直接接收 WasmGC

J-I 和 J-C 共享一份 `quickjs_jit` 宿主。442 B、472 B 两份 MoonBit 输入各完成 1,602 条双实例调用、状态核对和重建。247 B 与 249 B 两种递归编码各完成 514 条主序列。J-C 默认配置在这些目标函数确有原生执行，诊断包含进入前淘汰、解释、指令退出与恢复计数。未把编译成功当成所有调用均在最高优化层运行。三项上游屏障及并发回收测试均通过，无跳过。[上游检查与长调用](direct/README.md#上游屏障检查与仓库长调用) 分开记录强制走屏障、GC 窗口与弱引用。

- **结果首达。** runtime 已创建时，J-I 在全部 14 个业务点的首次结果均更快。对于 0 对短操作，计算 1、4 次时完整负载支持 J-I，12 至 128 次的已测点支持 J-C。8 次两轮方向不完全一致。加上 1,024 对短操作后，计算 0 次支持 J-I，16 至 128 次的测点支持 J-C，8 次未确认。这里一次计算为 `work(4096,57+i)`，不能把这些点变成跨模块自动切换阈值。
- **引用。** 访问中的对象在 GC 压力下保活，更新后的环可回收。连续陷阱后逻辑槽恢复，底层缓冲区仍可能保留指针。要求返回宿主即释放所有物理指针时，两种 J 路径均不满足。不要根据固定轮数 GC 推断泄漏。对 [4,096 次成环和连续 512 次陷阱](lab/SERIES.md#单项与热调用)，J-I 与 J-C 都没有跨两轮、两序稳定的速度优势。
- **预算。** 64 B 的单分配样例，J-I 在 383 B 对象额度下返回 42。J-C 首次要预取 8 × 48 B，于 383 B 拒绝、384 B 通过。24 函数的独立样例在 4,096 B 代码预算下记录 25 次原生、34 次解释，出现淘汰与重编译，256 B 下 59 次全解释。不能把配置值视作进程额度或硬性总上限。[原始对照](direct/README.md#两项预算与故障恢复)
- **取消。** J 的开关同时影响实例关闭语义。长循环关闭开关仍可能因取消而退出并可复用，短程序则可能在观察到预取消前完成。依赖严格入口取消时，应在宿主调用前独立检查上下文。未以主动 GC、轮询或回调证明纯机器码可异步抢占。

### 2. 允许同源重编

W-C 读取预构建的 2,086 B 线性文件，J-C 读取 442 B WasmGC 文件，来源均为 [limits.mbt](../syscall/wasm/limits.mbt)。文件体积相差 1,644 B，重编在构建阶段完成。该比较同时改变编译目标和引擎，仅能指导这两种部署方式的选择。16 MiB 限制只作用于线性内存。默认配置的独立样例能从 256 页增到 257 页，设上限后请求返回 −1，原内容不变。

J-C 在完整负载 14 点中有 13 点跨两轮、两序领先，1,024 对短操作加 128 次计算未确认。首次使用和已热调用的方向不同。首轮 1,024 对热短操作 p50 为 J-C 852 µs、W-C 225 µs，W-C 连续两轮各胜 30/30。64 次热整数工作也支持 W-C。长时间复用模块且业务集中在这两类热调用时，可优先试 W-C。启动频繁、单模块业务少时，直接 J-C 的准备代价更低。

### 3. 需要自主管理引用或持续装入不同模块

[共享实现](lab/README.md) 解决了三个可复现的问题。它能接收 I 不接受的两种隐式自引用样例，能把 jit/wasm 直接拒绝的原件交给普通后端，还能逐次检查临时根和失败初始化的释放。该实现单独可测，保留受限类型、导入和对象配额，不能代替通用 WasmGC runtime。相同对象数不代表采用相同的字节预算。

- L-C 相对 J-C 在 14 个端到端业务点均未取得优势。L-I 的首次结果比 L-C 更快，完整负载只在最短点获胜。若目标是普通 Wasm 后端兼容，计算较多时以 L-C 为基础，L-I 保留为差分对照。W-C 与 L-C 共享 Wazevo，后者需额外处理转换和 helper。
- L-Q 在 14 个完整业务点均慢于 L-C。首轮仅计算一次、无短操作时，L-Q 的 helper 注册和 guest 编译 p50 分别约 8.64、8.80 ms，L-C 分别约 0.15、0.58 ms。两组都从原件开始，编译 API 内无法独立拆开的成本合并统计。对已加载模块的 4,096 次成环，首轮 L-Q 约 7.40 ms、L-C 约 12.12 ms。两轮同序支持 L-Q 的密集引用、空回调与热短操作，热整数与连续陷阱则支持 L-C。批次结果未计一次性加载成本，不能直接抵消长期驻留。
- 64 份不同模块的独立驻留实验，在关闭、释放宿主引用与缓存并 GC 后，本轮 J-C、W-C、L-C 的新增匿名可执行映射归零，L-Q 仍有 264 KiB。每组输入不同，L 组此处使用 322 B 夹具的数值变体。不可把绝对体积当同一业务的横向排名，也不把解映射等同于 RSS 归零。
- L-Q 同 runtime 8 个同键冷请求可执行 8 次 Link，最终只有 1 次缓存写入。按键合并后留存从 40 KiB 降至 12 KiB。重复注册 host 也会累积。若使用 L-Q，应限制累计发布、复用已注册 host 和 compiled module、合并同键请求，必要时轮换进程。另需验证地址空间，[24 GiB 与 32 GiB 对照](lab/records/final/p20/address/comparison.csv) 显示在先前实例尚有预留的条件下，同名重建可能先碰到虚拟地址上限。
- Wazevo 持缓存时关闭顺序会改变留存。J-C 32 KiB 的 JIT 预算下，仅零调用模块表第 54 份就累计 33,264 B。长期动态加载要按实际模块数、实例、缓存、Go heap、映射与 RSS 分层监测。单个小模块通过不能保证无界装载可行。

**G 继续冻结。** 这里的证据覆盖直接 WasmGC 引擎与共享引用层，不覆盖原生 Go 帧的指针存活、跨帧回溯、调用约定、堆栈增长、无轮询抢占或动态注册。已确认的锁副本问题、尚未确定的 PIE 根因和未量化的缓存留存仍按[原计划](README.md)区分。本轮没有同口径的 G 体积数据。

## 补测与适用范围

**同源重编在长串短操作中可以收回首次加载成本。** [单独追加的四个点](lab/SERIES.md#附录--只增加短操作对数)保持整数工作次数为 0，沿用主实验的总时间口径。每点每组两轮各 30 对，共 960 个独立进程，另有 [16 份诊断](lab/records/short-series/eligibility.csv)。不把这组数据并入主表。

| 完整负载 | 2,048 对 | 4,096 对 | 8,192 对 | 16,384 对 |
|---|---|---|---|---|
| J-C 与 W-C | 未确认 | W-C | W-C | W-C |
| L-C 与 L-Q | L-C | L-C | L-C | L-C |

2,048 对时，第二轮合并顺序后 J-C 胜 18 对，但[先运行 W-C 的 15 对](lab/records/short-series/second/paired.csv#L234)中 J-C 只胜 7 对，配对差中位数也反向。4,096 对及以上的三个已测点，W-C 在两轮两序都胜过半。L-Q 在纯短操作段更快，计入准备后仍由 L-C 占优。各轮绝对时间存在变化，不能据此指定精确切换点，亦不外推到包含更多整数计算或引用分配的模块。

## 复跑

从仓库根执行。首轮和完整复跑使用 4 KiB 页的 Linux/amd64、Go 1.27.5、`GOAMD64=v1`、`CGO_ENABLED=0`、Python 3.12.14、Node.js 24.22.3、V8 13.6、strace 6.13。实跑需 git、可用的 WasmGC、可读的 procfs、可追踪本地子进程和足够的虚拟地址空间。初次构建需要可取得锁定依赖，本次复跑使用已填充的模块缓存和 `GOPROXY=off`。离线核查无需重做计时。

```sh
export GOWORK=off GOENV=off GOTOOLCHAIN=local GOAMD64=v1 CGO_ENABLED=0 GOMAXPROCS=4
python3 -B experiments/wasmgc/run.py check

base=$(mktemp -d)
python3 -B experiments/wasmgc/run.py p15j --out "$base/p15j"
python3 -B experiments/wasmgc/run.py p16 --out "$base/p16"
python3 -B experiments/wasmgc/run.py full --out "$base/full"
python3 -B experiments/wasmgc/lab/scale.py --out "$base/short-series"
```

- [统一入口](run.py)要求全新的绝对输出目录。单项入口均重跑 I 基线及相应后端的基础驻留和调度。完整流程另含扩展驻留、P17–P21。最后一条是独立的短操作补测，使用归档的前序资格检查。新运行有排除或缺项时，应先看逐项记录，不能套用本报告的方向。
- [早期取舍](lab/GATES.md)与[试跑记录](lab/records/pilot/)保留当时状态。[主实验环境](lab/records/final/environment.json)记录采集时的 HEAD 和工作树摘要。首轮 68 份 lab 文件与 [d1e3d7334e59](https://github.com/xowenx/wasm-go-jit/commit/d1e3d7334e59670e8ae7864b064b972792c7dc150a610bee37057a7622bac0cc) 一致。完整复跑 69 份与 [5bce02abb29b](https://github.com/xowenx/wasm-go-jit/commit/5bce02abb29bfb3f9cf644d6d9b5da855a1864147c14538116d5a6f879ccb0fb) 一致。补测另存[环境与源码摘要](lab/records/short-series/environment.json)，采集后为纳入附录更新了制表脚本与文档。
- [第二轮完整记录与两个独立入口](lab/records/replication/README.md)均已复跑并从归档还原。`progress.json` 的完成状态只描述驱动。P19 失败、P20 拒绝和预取消失败均保留。[离线检查](lab/recheck.py)对照错误预期及缺失证据做反例验证，[独立复算](lab/recount.py)另从两轮原始记录核对每轮 6,480 行样本和 3,810 行统计。[生成表](lab/series.py)只把两个顺序、两轮中配对差中位数同向且分别胜过半的结果列为有方向。
