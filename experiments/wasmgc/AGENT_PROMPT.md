# Agent 任务书 · 先验证 WasmGC JIT，再比较 wazero 与 QBE

请在 `xowenx/wasm-go-jit` 的 `research/wasmgc-p15-p21` 分支上，以包含本任务书的最新提交为起点，**按 [POC 计划](README.md) 实现 P15-J 和 P16–P21**。先交付 go-quickjs 的独立验证，再交付线性 Wasm 基线和三后端冒烟，随后按证据推进 lowering、差分测试与性能比较。完成代码、测试和实验，保留失败与未测项。

需要回答三个问题。现有 JIT 能否直接运行真实 WasmGC 并可靠管理 Go 堆引用？允许重编为线性 Wasm 时，官方 wazero 有何代价？共享 lowering 能解决哪些已复现的问题？L-Q 只复用 `modernc.org/jit/wasm`，不自行生成 QBE IR，不修改指针位图或 Go runtime。原生 Go 帧 G 继续冻结。

## 准备

阅读 [完整计划](README.md)、[P15-I 实测](interpreter/README.md)、[旧 shadow stack](../shadow-stack/README.md) 和 [P14](../loader/next/README.md)。在仓库根目录复跑已有基线。

```sh
python3 -B experiments/wasmgc/interpreter/run.py
python3 -B experiments/wasmgc/interpreter/run.py --trace --v8 --stress
```

完整命令需要支持 WasmGC 的 Node.js 和可用的 Linux strace。缺少某一能力时单独执行其余选项，列出缺少的证据。保留 I 的隐式 rec 拒绝和 trap 后根延迟清扫记录。不要改写历史结果。复用 P14 生成器时像 [run.py](interpreter/run.py) 一样在临时树运行副本。

首轮使用 Linux/amd64、Go 1.27.5、`CGO_ENABLED=0`。隔离 Go module 与构建入口，保存起始提交、锁定依赖、实际构建信息和复跑命令。运行 guest 时不加载 Go 插件，不内嵌或调用 Go 编译器，不启动外部编译或链接进程。检查依赖图和宿主进程追踪。编译宿主、V8 对照和外部超时监督单独运行。 每个引擎在独立进程中运行。darwin/arm64 需要目标平台实测，缺少该平台时注明未测。

## 第一批交付 · P15-J 直接运行 WasmGC

1. 锁定 [go-quickjs/wasm](https://github.com/go-quickjs/go-quickjs/tree/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm) `2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454`。用同一份 `-tags=quickjs_jit` 二进制，分进程选择 J-I（`NewRuntimeConfigInterpreter`）和 J-C（`NewRuntimeConfigCompiler`）。两组直接接收 WasmGC，禁止替换成已降级产物。
2. 核对 [原件和派生件摘要](../loader/next/artifacts/p14/inputs.sha256)，对 442 B、472 B 各做 P20 的 1,602 次双实例对照。再测 nodes 的 247 B 隐式与 249 B 显式 rec，接受的版本均跑 514 次调用。逐个记录拒绝、越界、trap 后恢复、释放与重建。
3. 参考 [P14 计数器](../loader/next/p14/go.py#L35-L74)，分阶段记录 `JITAvailable`、`ReadJITStats`、编译与解释函数体、拒绝、优化、指令退出、OSR 及代码淘汰。用独立诊断构建确认关键函数是否进入原生代码，排除入口检查时已遭淘汰的情况。J-I 作负对照。区分原生、解释、混合与证据不足。不得仅凭 compiler 配置或编译数量认定全程原生执行。
4. 按计划在固定提交的临时源码树运行 `TestJITReferences`、`TestJITSameWorkWhileMarking`、`TestJITReferencesUnderCollection`。逐项检查通过、失败与跳过。另用仓库的引用密集用例记录调用与 GC 的重叠窗口，验证分配、覆盖、成环、保活和释放。区分强制屏障路径、真实并发 GC 和对象回收证据。`gccheckmark` 子进程结果不用于判断抢占。
5. 分别调节 `WithMemoryLimit` 和 `WithJITMemoryLimit`，记录触发条件、错误、淘汰、重编译与预算回退。单 P、多 P 下分别开关 `WithCloseOnContextDone`，观察长循环中的 GC 进展、取消和实例状态。执行下节驻留检查。交付可单独复跑的 P15-J 入口与报告，P14 历史结果只作参照。

## 第二批交付 · P16 线性基线与三后端冒烟

**W-C 单列。** 用官方 wazero `2ab480b55fa408d6b35df97fe32a60d08bd6e201` 的 Wazevo 运行 [2,086 B 线性产物](../syscall/wasm/limit.wasm)，核对 [P14 摘要](../loader/next/artifacts/p14/linear.log)，复跑双实例业务序列与关闭重建。默认配置和 `WithMemoryLimitPages(256)` 分开测，独立样例验证 16 MiB 线性内存边界。不要将其当成进程额度或 WasmGC 支持证据。

**三个 L 后端。** 无论 P15-J 哪个模式失败，都继续独立执行下列实验。

1. 在 `experiments/wasmgc/` 下接三个适配器。L-I 和 L-C 使用与 W-C 相同的官方 wazero 提交，分别显式指定 interpreter 和 Wazevo。L-Q 使用 `modernc.org/jit/wasm v0.6.0`、`modernc.org/jit/qbe v0.7.0`、`modernc.org/qbe v0.20.5`。只把 jit/wasm 计为编译组，它的 `NewRuntimeConfigInterpreter` 同样会使用编译器。
2. 三组直接读同一份 [322 B lowered.wasm](../shadow-stack/lowered.wasm)，核对计划中的 SHA-256。按 [签名](../shadow-stack/lowered.wat) 绑定 `env.phase` 及五个 `heap` 函数。适配器只做 API 绑定，复用同一套 Go 对象与槽语义。每次调用使用独立根帧。另测 P14 的原件和派生件直送 jit/wasm 的实际结果，单独报告。
3. 同一实例执行 `probe(4096,0)`、512 次 `probe(5,1)`、再一次 `probe(4096,0)`。用 [V8 参考逻辑](interpreter/reference.mjs) 独立核算两次返回 42、phase 1–6、hash 1295462523 和 −1100062597。每次 trap 必须为 unreachable，不触发 phase，hash 保持不变，返回宿主时临时根恢复基线。再检查双实例、关闭重建、复用与重复注册 helper 的差异。
4. 先保存原始日志、命令、输入摘要、后端证据与逐组结果表。区分宿主构建、decode、validate、compile、link、start、调用与清理失败。有失败就留下最小复现，继续独立工作。不能把原件拒绝算作成功，不能从 P16 推断已实现 WasmGC。

### P16 调用边界验收

- 三组按计划核对模块、导入名、参数与结果、操作用途和 ABI 版本。版本通过夹具清单与宿主配置核对，不改写 322 B 输入。L-Q 只用 `modernc.org/jit/wasm` 的公开 host API 和导出函数 `Call`。保留其 ABI0 桥接，不取裸 PC 拼 Go `func`，不把 Go 函数值地址交给 ABI0，不自行生成汇编桩。
- 故意缺失导入、修改参数或结果类型、提供错误版本，要求在 start 或首次调用前拒绝且无回调。另在测试中互换同签名的 `heap.next` 与 `heap.value`，要求绑定检查或行为对照检出。直接记录实际 helper 的执行顺序。仅对 322 B 夹具核对正常路径 13 次、trap 路径 5 次 `heap` 调用，后者无 `env.phase`。分别保存 trap 时和宿主清理后的根数。
- 独立验证 Go → guest → Go 回调中的 i32/i64 参数与返回值、强制 GC 和跨实例嵌套调用。交付绑定清单、正反例结果、首个差异及原始日志。L 组调用边界未通过时保留失败记录，排除对应的速度比较，继续其他组合。

### 驻留检查与后续投入

- 对 J-I、J-C、W-C 和三个 L 后端，在有时间和内存上限的进程中分开测多实例复用、同字节重编和连续加载不同模块。对照缓存与宿主引用，分阶段记录编译、注册、Go heap、可执行映射、RSS、关闭和 GC 后增量。区分实例清理、代码淘汰、空间复用与实际解映射。QBE 已注册代码按进程常驻核算，Wazevo 的 finalizer 不保证同步执行。
- 输出逐输入、逐模式的证据表和投入判断。若 J-C 满足目标，P17–P19 只做四个输入及必要变体和反例的可比实现。若 J-C 有缺口，加入复现该问题的最小用例。优先 L-I 与 L-C，L-Q 保留有界对照。某一组失败时继续其他组合。若 L 全部阻塞，列出未完成项并继续 J、I、W-C 可验证的部分。

## 第三批交付 · P17–P20

- **P17** 从 [MoonBit 原件、派生件与摘要](../loader/next/artifacts/p14/inputs.sha256)、[nodes 原件](../shadow-stack/nodes.wasm) 和显式 rec 变体开始。按实际二进制构建有类型的表示，保留原始偏移和索引。优先复用已有组件，列明许可证与覆盖缺口。按计划加入非法输入与超出子集的拒绝用例。
- **P18** 共享 lowering，保留普通 Wasm 数值、控制流与内存操作，检查带参数 loop、i32 环绕、start、索引重写和私有导入冲突。每份原件产出一份再校验的普通 Wasm、版本化 helper 清单及源映射。复验绑定契约，确认 ABI 版本或清单变化后旧绑定不会命中适配层缓存。三后端消费相同字节。旧夹具的固定布局到 P16 为止。
- **P19** 用 Go 可扫描的根和指针字段保存对象图。机器码仅持有受检句柄，0 为 null。验证 start 时绑定、别名、环、重入、跨调用保活、过期和跨实例槽。对正常返回、trap、取消、失败初始化和关闭逐项验收。用弱引用、活跃对照、故意漏清槽和错误预期值验证探针，记录单次长调用中的脱根与后续回收。
- **P20** 对 I、J-I、J-C 和各可运行 L 后端分别验证 442 B、472 B 的 [1,602 条双实例调用](../loader/next/p14/cases.py)。区分普通返回 −1、−2 与索引 32、−1 的 bounds trap，检查恢复与全部 32 个单元。两种 nodes 编码在直接引擎和共享前端分别测试，与模型和 V8 比对。补测常数、长度、类型索引变体和引用密集负载。独立监督单 P 与多 P 长循环，区分 polling、GC 进展、取消及异步抢占。可复用环境、版本和输入一致的记录。W-C 只参加支持的业务与调度对照。

## 第四批交付 · P21 与决策报告

逐负载确认执行模式。语义及适用的根检查通过后，才能纳入速度排名。L 组还需通过 P16 调用边界与 P18 绑定复验。混合与回退单列。复用 [P14 的 14 个负载点](../loader/next/p14/series.py#L24-L39)，每个有效配对每点 30 对独立进程，先后各 15 对。

- J-I 与 J-C 比同一引擎的执行模式。J-C 与 W-C 比同源业务的两种部署方式。J-C 与 L-C 比同一 442 B 原件的直接运行和 lowering。J-C 缺席时按计划保留合格的 J-I 对照。
- 保留 I 与 L-I、L-I 与 L-C、L-C 与 L-Q 的配对。L 组端到端从原件开始计入 lowering。W-C 使用已构建的线性产物。322 B 夹具不进业务排名。整数循环和引用密集用例分开报告。
- 分开测进程冷启动、runtime 初始化后到首次结果、完整负载、宿主与 helper 初始化、后端单独成本、热调用和缓存命中。核对 checksum、balance 和执行模式。计时移除诊断探针、强制 GC、日志和追踪。按执行顺序分别报告 p50、p95、配对差及胜场。

扩展驻留测试，增加同键并发冷 miss、共享与独立缓存、多份不同模块和 host 重复注册。记录实际编译及 Link 次数、worker 与编译单元数、代码预算、映射和关闭后留存。记录停止原因，标明无法直接测量的指标。

## G 支线的范围

本轮不执行 P15-G.1–P15-G.5，也不启动 P16-G。保留 [计划](README.md) 的符号 ABI、双向桥接、X15/R14、ABIInternal 闭包与 RDX、跨帧 GC 和注册前拒绝要求。禁止去掉 `.abi0` 或 `-fm` 猜测入口，不执行错误 ABI 的地址。保留非空 itab 拒绝、单写者、ET_EXEC 和整版容量限制。区分已确认的锁副本问题、待验证的 PIE 根因和未量化的缓存驻留。本轮不改 Loader。

## 交付约束

- 把新增驱动、测试和报告放在本研究分支的 `experiments/wasmgc/` 下。不要改变历史记录、上游仓库或 GoEngine 默认行为，不合并 main。禁止按文件名、摘要、固定偏移或导出名派发业务答案，禁止替换输入、静默回退或削弱断言。
- 提交可单独复跑 P15-J、P16 和完整流程的入口、测试、依赖锁定、环境、原始日志与 CSV、汇总脚本和中文报告。逐项标为通过、明确拒绝、失败或未测。给出首个差异的原始错误、偏移、输入、实例和调用序号。仅将确有证据的测量纳入结论。
- 分别为直接接收 WasmGC、允许同源重编、长期加载不同模块给出结论和失效条件。明确哪些证据支持 J-C，何时优先 W-C，L 解决了哪些问题，QBE 的收益能否覆盖常驻成本，以及哪些原生 Go 帧需求仍待验证。
