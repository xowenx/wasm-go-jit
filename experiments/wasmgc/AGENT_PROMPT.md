# Agent 任务书 · 在同一份 Wasm 上比较 wazero 与 QBE

请在 `xowenx/wasm-go-jit` 的 `research/wasmgc-p15-p21` 分支上，以包含本任务书的最新提交为起点，**实现并验证 [P16–P21](README.md)**。先交付 P16 三后端冒烟和可复跑记录，再继续共享前端、根管理、差分测试与合格组合的测量。请直接完成代码、测试和实验，保留失败结果。

本轮要判断，Go 显式管理 WasmGC 引用时，是否值得让 Wazevo 或 QBE 承担普通 Wasm 执行。先复用 `modernc.org/jit/wasm`。不自行生成 QBE IR，不修改 QBE 的指针位图或 Go runtime，不把 `cmd/compile` 接入 L 路线。原生 Go 帧 G 独立保留，本轮不实施。

## 准备

阅读 [完整计划](README.md)、[P15-I 实测](interpreter/README.md)、[旧 shadow stack](../shadow-stack/README.md) 和 [P14](../loader/next/README.md)。在仓库根目录复跑已有基线。

```sh
python3 -B experiments/wasmgc/interpreter/run.py
python3 -B experiments/wasmgc/interpreter/run.py --trace --v8 --stress
```

完整命令需要支持 WasmGC 的 Node.js 和可用的 Linux strace。缺少某一能力时单独执行其余选项，列出缺少的证据。保留 I 的隐式 rec 拒绝和 trap 后根延迟清扫记录。不要改写历史结果。复用 P14 生成器时像 [run.py](interpreter/run.py) 一样在临时树运行副本。

首轮使用 Linux/amd64、Go 1.27.5、`CGO_ENABLED=0`。隔离 Go module 与构建入口，保存起始提交、锁定依赖、实际构建信息和复跑命令。运行 guest 时不加载 Go 插件，不内嵌或调用 Go 编译器，不启动外部编译或链接进程。检查依赖图和宿主进程追踪。编译宿主、V8 对照和外部超时监督单独运行。

## 第一批交付 · P16

1. 在 `experiments/wasmgc/` 下接三个适配器。L-I 和 L-C 使用 P14 上游 wazero `2ab480b55fa408d6b35df97fe32a60d08bd6e201`，分别显式指定 interpreter 和 Wazevo。L-Q 使用 `modernc.org/jit/wasm v0.6.0`、`modernc.org/jit/qbe v0.7.0`、`modernc.org/qbe v0.20.5`。只把 jit/wasm 计为编译组，它的 `NewRuntimeConfigInterpreter` 同样会使用编译器。
2. 三组直接读同一份 [322 B lowered.wasm](../shadow-stack/lowered.wasm)，核对计划中的 SHA-256。按 [签名](../shadow-stack/lowered.wat) 绑定 `env.phase` 及五个 `heap` 函数。适配器只做 API 绑定，复用同一套 Go 对象与槽语义。每次调用使用独立根帧。另测两个 P14 原件直送 jit/wasm 的实际结果，单独报告。
3. 同一实例执行 `probe(4096,0)`、512 次 `probe(5,1)`、再一次 `probe(4096,0)`。用 [V8 参考逻辑](interpreter/reference.mjs) 独立核算两次返回 42、phase 1–6、hash 1295462523 和 −1100062597。每次 trap 必须为 unreachable，不触发 phase，hash 保持不变，返回宿主时临时根恢复基线。再检查双实例、关闭重建、复用与重复注册 helper 的差异。
4. 先保存原始日志、命令、输入摘要、后端证据与逐组结果表。区分宿主构建、decode、validate、compile、link、start、调用与清理失败。有失败就留下最小复现，继续独立工作。不能把原件拒绝算作成功，不能从 P16 推断已实现 WasmGC。

### P16 调用边界验收

- 三组按计划核对模块、导入名、参数与结果、操作用途和 ABI 版本。版本通过夹具清单与宿主配置核对，不改写 322 B 输入。L-Q 只用 `modernc.org/jit/wasm` 的公开 host API 和导出函数 `Call`。保留其 ABI0 桥接，不取裸 PC 拼 Go `func`，不把 Go 函数值地址交给 ABI0，不自行生成汇编桩。
- 故意缺失导入、修改参数或结果类型、提供错误版本，要求在 start 或首次调用前拒绝且无回调。另在测试中互换同签名的 `heap.next` 与 `heap.value`，要求绑定检查或行为对照检出。直接记录实际 helper 的执行顺序。仅对 322 B 夹具核对正常路径 13 次、trap 路径 5 次 `heap` 调用，后者无 `env.phase`。分别保存 trap 时和宿主清理后的根数。
- 独立验证 Go → guest → Go 回调中的 i32/i64 参数与返回值、强制 GC 和跨实例嵌套调用。交付绑定清单、正反例结果、首个差异及原始日志。L 组调用边界未通过时保留失败记录，排除对应的速度比较，继续其他组合。

## 第二批交付 · P17–P20

- **P17** 从 [MoonBit 原件、派生件与摘要](../loader/next/artifacts/p14/inputs.sha256)、[nodes 原件](../shadow-stack/nodes.wasm) 和显式 rec 变体开始。按实际二进制构建有类型的表示，保留原始偏移和索引。优先复用已有组件，列明许可证与覆盖缺口。按计划加入非法输入与超出子集的拒绝用例。
- **P18** 共享 lowering，保留普通 Wasm 数值、控制流与内存操作，检查带参数 loop、i32 环绕、start、索引重写和私有导入冲突。每份原件产出一份再校验的普通 Wasm、版本化 helper 清单及源映射。复验绑定契约，确认 ABI 版本或清单变化后旧绑定不会命中适配层缓存。三后端消费相同字节。旧夹具的固定布局到 P16 为止。
- **P19** 用 Go 可扫描的根和指针字段保存对象图。机器码仅持有受检句柄，0 为 null。验证 start 时绑定、别名、环、重入、跨调用保活、过期和跨实例槽。对正常返回、trap、取消、失败初始化和关闭逐项验收。用弱引用、活跃对照、故意漏清槽和错误预期值验证探针，记录单次长调用中的脱根与后续回收。
- **P20** 每个 L 后端对 442 B 和 472 B 输入分别跑 [1,602 条双实例调用](../loader/next/p14/cases.py)。区分普通返回 −1、−2 与索引 32、−1 的 bounds trap，检查恢复与全部 32 个单元。两种 nodes 编码均通过新前端重做 P16 序列。与模型和 V8 做差分，增加常数、长度、类型索引变体。独立监督单 P 和多 P 长循环，区分 polling、GC 进展、取消及异步抢占。

## 第三批交付 · P21 与决策报告

仅对语义和根检查合格的输入及模式计时。L 组同时要求调用边界验收通过。复用 [P14 的 14 个负载点](../loader/next/p14/series.py#L24-L39)，优先做 I 与 L-I、L-I 与 L-C、L-C 与 L-Q 三组配对，每点 30 对、先后各 15 对。端到端从原件开始计入 lowering，分开测后端单独成本、宿主与 helper 初始化、首次结果、完整负载、热调用和缓存命中。校验 checksum 与 balance，强制 GC、日志和追踪移出计时区。

有界测量相同字节顺序与并发冷 miss、共享与独立缓存、多份不同模块、host 重复注册。记录实际编译及 Link 次数、worker 与编译单元数、Go heap、可执行映射、RSS 和关闭后留存。将 QBE 已注册代码按进程常驻核算。区分缓存命中、实例回收、编译缓冲释放和代码卸载。无法直接测的指标写明限制。

## G 支线的范围

本轮把 P15-G.1–P15-G.5 标为未执行，不能用 L-Q 结果代替。后续若重启 G，按 [计划末节](README.md) 分别验收目标符号与 ABI、双向桥接和 X15/R14、ABIInternal 工厂与闭包环境（amd64 的 RDX）、跨帧 GC 与异常、注册前拒绝。不得去掉 `.abi0` 或 `-fm` 猜测入口，不执行错误 ABI 的地址。五项通过后再推进 P16-G。区分源码中发现的风险和已复现的故障。目前没有证据表明历史样例实际发生过错绑。

## 交付约束

- 把新增驱动、测试和报告放在本研究分支的 `experiments/wasmgc/` 下。不要改变历史记录、上游仓库或 GoEngine 默认行为，不合并 main。禁止按文件名、摘要、固定偏移或导出名派发业务答案，禁止替换输入、静默回退或削弱断言。
- 提交可单独复跑 P16 和完整流程的入口、测试、依赖锁定、环境、原始日志与 CSV、汇总脚本和中文报告。逐项标为通过、明确拒绝、失败或未测。给出首个差异的原始错误、偏移、输入、实例和调用序号。仅将确有证据的测量纳入结论。
- 最终给出各负载优先选择的路线、选择依据和失效条件。明确回答哪些结果支持 Go 根槽方案，QBE 的收益能否覆盖编译和常驻成本，以及哪些需求仍需 G 路线验证。
