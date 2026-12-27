# P17–P20 · 从 WasmGC 原件到可复核的共享实现

**适用于本目录声明的子集。** 23 份输入各生成一份普通 Wasm，同一产物分别进入 L-I、L-C、L-Q。三组在业务、环、陷阱恢复及绑定检查上通过。预先取消的短调用有独立失败记录。选型见[总报告](../REPORT.md)，完整原始证据见 [records/final](records/final)。

## 复现与记录范围

从仓库根目录执行下列命令。`check` 不改动归档，不需要计时。`full` 复跑 P15-I、P15-J、P16、驻留、共享实现和 P21，把结果写入新目录。工具链、权限与依赖见[总报告](../REPORT.md#复跑)。

```sh
python3 -B experiments/wasmgc/run.py check
base=$(mktemp -d)
python3 -B experiments/wasmgc/run.py full --out "$base/full"
```

- [环境](records/final/environment.json) 的 `head` 是开始采集时已提交的工作基线，`sources` 对应当时工作树。首轮 68 份源文件可在 [d1e3d7334e59](https://github.com/xowenx/wasm-go-jit/commit/d1e3d7334e59) 核对。随后只调整了驱动排版和复核代码。每次复跑独立保存来源、依赖、实际二进制信息和执行时间。
- [build.py](build.py) 将同一宿主模板与 [i](host/i/go.mod)、[j](host/j/go.mod)、[w](host/w/go.mod)、[q](host/q/go.mod) 各自的锁文件复制到临时模块。锁定的源码由 Go module 校验，另跑 vet，核对最终依赖和构建参数。宿主与 V8、Go 编译及外部监督进程分离。[实际构建](records/final/build/)与 [进程追踪](records/final/p20/trace/)分别留档。`j` 和 `jd` 都可以切换 J-I/J-C，只有后者含分派探针。L-Q 只调用 jit/wasm 公开接口。
- [control.py](control.py) 在临时目录生成固定夹具，逐进程配置模式、输入、P、环境和截止时间。语义对照用 32 GiB 的地址空间上限，其他受限子进程默认 24 GiB。非追踪子进程每约 40 ms 抽样核对 512 MiB RSS 上限，不能保证看到所有峰值。追踪组由 strace 启动宿主，RSS 限额不作为该组的证据。计时不用追踪、抽样和主动 GC。各次命令由字段 `binary mode action case.wasm args...` 还原。
- [recheck.py](recheck.py) 复算原始 JSON、CSV、顺序与验收条件，并在内存里故意破坏根、期望值、分派和指令退出记录，要求检出。旧的 [P17](records/p17/)、[P18](records/p18/) 和 [P19](records/p19/) 留存首批记录。[pilot](records/pilot/) 保存试跑、错误及反例，包含 [24 GiB 初测](records/pilot/p20-24g/)、[第一次取消后重建](records/pilot/root1.jsonl)、[额外复核](records/pilot/review/) 和 [补充用例初测](records/pilot/expanded/)。各轮不可相加当独立样本。
- [P15-J/P16 补充核验](early_audit.py) 直接读取 40 份原始日志。覆盖双构建和模式、遗漏函数、错误的越界种类、嵌套调用漏清、仅改模型或同时改模型与结果等负对照。允许弱引用失效的时点随调度变化。

## P17 · 二进制、类型和控制流

[87 份输入](records/final/p17/acceptance.csv) 中有 39 份接受、21 份格式错误、16 份验证失败、11 份合法但不在子集。23 份正向实验输入之外，有 64 份边界和反例，其中 16 份应接受。[V8 独立验证](records/final/p17/v8.jsonl) 核对可接受性。错误分类和字节偏移来自前端，V8 的 true/false 不能证明错误类别。完整 [IR](records/final/p17/ir.jsonl.gz) 逐条保留输入摘要、类型与函数原始编号、分支目的地、标签签名、指令前后栈、起止位置。字节位置从 0 计，区间右端不含。

[解码](front/read.go)和[验证](front/validate.go)只依赖 Go 标准库。四个原件要求保留原始偏移与类型组编码，因此没有先经 WAT 重排。Go 侧复用既有引擎的二次验证、P14 生成器和 P15-I 的固定输入校验。官方 wazero 和 jit/wasm 不能直接验证这些 GC 输入，I 对合法隐式 rec 有已知拒绝，go-quickjs 内部结构也不直接提供本转换所需的逐操作栈和重写映射。故实现了一份受限解码器，未移植上游引擎解析代码，也不对其他 Wasm 模块宣称完整验证。

| 范围 | 处理方式 |
|---|---|
| 类型 | i32、i64，单结果函数，单成员递归类型的两种编码，至多两个 i32 或具体引用字段的 struct、i32 array。保留原始 index，另对结构等价的封闭类型做规范化 |
| 数值与内存 | 整数常量、比较、算术与位操作、符号扩展、整数转换，单个 32 位线性内存及整数 load/store、size/grow。索引 0 的合法补长编码在输出时规整为单字节 |
| 控制流 | `block`、带参数 `loop`、`if/else`、`br/br_if`、`return`、直接 `call`、`drop`、数值 `select`、局部与全局读写、`unreachable`。拒绝会隐式丢弃活引用的分支 |
| 引用 | `ref.null/is_null/eq/as_non_null`、`struct.new/get/set`、`array.new/get/set/len`。允许内部函数传入和返回引用，外部接口不能导入或导出引用 |
| 模块 | 保留原始 section 边界，检查顺序、重复、空段和 data count。非空表、元素、数据、标签、多成员 rec、显式子类型、浮点、打包字段、多结果及未实现 opcode 不进入后端 |
| 导入 | 用户仅可导入 `env.phase(i32) → ()`，不能直接重导出，也不能使用 `__gc_lab` 前缀。普通 guest 可导出包装函数。私有 helper 只由受检转换产生 |

实现有 1 MiB 模块、8,192 项向量、4,096 个局部位置等实验上限。遇到已超出子集的特性即可停止，所以不保证为同时包含多种错误的任意输入穷尽分类。检查补长 LEB、非法前向引用、截断和错误签名的用例见[生成器](fixtures/negative.py)和[逐段截断测试](front/read_test.go)。

本轮引用的上游许可按所锁版本检查。go-quickjs 使用 [MIT](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/LICENSE)，[官方 wazero](https://github.com/tetratelabs/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/LICENSE)及 [I 的 fork](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/LICENSE) 为 Apache-2.0。jit/wasm v0.6.0、jit/qbe v0.7.0、qbe v0.20.5 的模块根 LICENSE 为 BSD 三条款，qbe 另带 LICENSE-QBE、LICENSE-LIBQBE，jit/wasm 另带 WebAssembly 测试集许可。V8 通过已安装的 Node 独立执行，未分发引擎二进制。

## P18 · 生成一次，验证每个消费者

[emit.go](front/emit.go) 先收集必需操作，再重写类型、函数、导出、调用和 start 编号。每条来源指令关联一段普通 Wasm。私有 helper 最后一个 i32 为来源字节偏移。每个产物含 [Wasm、清单、位置映射及摘要](records/final/p18/products/)，共 23 份。发射后用受限前端重新检查，另由 V8 和三个后端验证。普通整数与内存路径先用独立的 77 B 样例验证带参数循环、环绕、非对齐存取、尾部越界与恢复。

| 源字节 | 产物 B | 导入数（含原导入） | 指令映射数 | 原函数 → 产物函数 |
|---|---:|---:|---:|---|
| [442](records/final/p18/products/original.json) | 602 | 9 | 117 | 0–3 → 9–12，含 start |
| [472](records/final/p18/products/trap.json) | 642 | 9 | 123 | 0–4 → 9–13 |
| [247](records/final/p18/products/nodes.json) | 467 | 7 | 75 | 0 保留，1、2 → 7、8 |
| [249](records/final/p18/products/explicit.json) | 467 | 7 | 75 | 同上 |

两种 nodes 产物长度相同，来源位置不同会改变字节。要求一致的是每份原件的三个消费者。[72 个进程](records/final/p18/bindings.csv) 包括 3 次独立数值对照和 69 次绑定测试。共 456 次负对照，包括版本、用途、缺失、名称、形参、结果和同签名互换，均在首次回调前拒绝。对照正确绑定的重复命中。旧 322 B 手写夹具没有进入 P17–P21 的业务比较。

[适配器缓存](front/bind.go) 限于当前 runtime。键包括版本、完整清单摘要和产物摘要。验证在缓存读取之前，旧绑定不能通过。供语义测试使用的产物来自同一可信生成流程，摘要用于一致性检查。计时子进程不提供预生成产物，每次从原字节重新解码、生成、复验、绑定。三个消费者均核对产物和清单摘要。

[第二轮反例](records/pilot/review/results.log) 发现三处边界。缺少 `phase` 接收函数时，原适配器允许 start 先执行两个私有操作，现于宿主注册前失败。直接重导出宿主导入时，调用者身份不符合约束，现前置列为不支持。补长的 `memory.size/grow` 索引 0 通过 V8，官方后端原先拒绝，现由前端发射规范的零字节。三组均补测。

## P19 · 引用持有者和释放条件

[对象层](roots/roots.go) 使用 Go 指针字段、对象切片和可扫描的 map。guest 只能操作受检 i32 编号。0 表示 null，非零编号由进程单调分配。查询要在当前帧命中，访问对象时还要检查类型等价和可空性。编号不重用，超过 32 位后拒绝后续分配。这是验证隔离的实现，长生命周期必须另做代际或进程轮换设计。单个数组另有 2²⁰ 个元素的实验上限。当前实现允许同步重入，不承诺同一实例被多个 goroutine 无锁并行调用。

| 引用位置 | 建立、转移与释放 |
|---|---|
| 操作数与 locals | 每个非空拥有者持独立票号。读取 local 复制票号对应的对象引用，写入时先保住新值再释放旧值。tee 为局部和栈分别保留所有权。按对象指针判等 |
| 内部函数 | 调用把参数票号移交 callee。返回引用已有独立所有权，再释放其余参数和局部。函数内不使用独立 Go 引用帧。显式 return 和分支到函数出口分别由 slot、branch 覆盖 |
| globals、struct 字段 | 存储 Go 指针。写入消费临时票号，读取建立新票号。覆盖写可断开原有图。guest 可写线性内存不承担私有根表 |
| 外部调用 | [实例激活](host/lower/provider.go.txt)在 start 前建立。首次回调绑定真实 module，后续核对调用者。每次从 Go 调入 guest 为独立逻辑帧。顺序调用可复用已清空的存储，重入使用单独的活跃表 |
| 退出 | 正常返回前要求活票号为零。trap 和取消先快照再清空，先前已提交的 global 或字段写入保留。失败 start 丢弃未发布状态。取消确实关闭实例时，最外层返回即清全局，宿主仍显式 Close 以解除 runtime 的名称注册 |

[69 份进程结果](records/final/p19/roots.csv) 中 68 份通过、1 份失败。见[原始事件](records/final/p19/events.jsonl)、[生命周期探针](host/lower/lifetime.go.txt)、[补充探针](host/lower/edges.go.txt)和[对象层单元测试](roots/roots_test.go)。

- **正常与异常。** 247 B 和 249 B 各在三个 L 组跑两次成功与中间连续 512 次陷阱。正常期峰值 4。每次陷阱存在 2 个临时根，返回宿主为 0，恢复调用的 phase 和 hash 均正确。双向环在 phase 1–4 依赖一个根，两条边和两个弱引用均仍在。5–6 逻辑根为零，在本轮观察窗内弱引用失效。
- **探针反证。** 在真实执行中额外占一槽。phase 5–6 仍有一个根、两个对象均活，正常返回检查报 `unreleased handle on normal return`，清理后弱引用失效。未把释放延迟硬编码为泄漏。独立控制改变预期结果见 [oracle 测试](records/final/p20/negative.log)。
- **别名与生存期。** 同实例嵌套调用故意 trap，另一实例正常返回，回到外层后再检查身份。过期、越界、不同实例、嵌套帧、关闭及名称复用均拒绝误用。slot 与 branch 在唯一根位于调用者操作数栈时触发 GC，读取后再观测脱根。dense 的每次 `churn(4096,seed)` 产生 8,192 个对象，每次覆盖后只需新环，另测显式 release 和未 release 就关闭实例。
- **单次长调用。** 三组各三次 spin，phase 2 已脱根，独立 goroutine 在 phase 2 和 3 之间请求并完成 GC。九次均在 phase 3 前看到弱引用失效，随后正常返回 42。窗口检查要求 `drop < request ≤ done < phase3 < return`。启用了取消轮询，此证据不判定无轮询时的异步抢占。
- **start。** 已提交一个全局根再失败的同名初始化两次都未发布，清理后全局数为零。dirty 在失败点另有一临时根，两类根均清空。缺失真实 phase 接收函数在注册前被拒。
- **取消。** 在环仍有一个局部根时取消，三组清零并重建成功。L-Q 报关闭后，名称仍在 runtime 中，立即同名重建被拒。显式 `Close()` 后名称移除，再建成功。可对照 [Poll 和 CloseWithExitCode](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/module.go#L491-563) 与 [forget](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/runtime.go#L241-255)。
- **失败。** 111 B owned 的 `test` 已在 start 建立 global。预先取消后 L-I、L-C 返回错误并释放，L-Q 仍执行了两个回调，未报告取消。宿主显式清理，保留失败。该场景要求在短调用入口就观察取消，不满足此要求时不能推荐。
- **最小配额。** 复用 P15-J 的 64 B 输入，按一次顶层调用可请求的对象个数限制，0 个时在源偏移 43 拒绝，1 个时返回 42。这里不做字节额度等价推断。L 的票号数、Go heap、代码预算和进程资源是不同指标。

弱引用观察以实际时间窗为限。未失效时脚本会标 `unconfirmed`，回收不是业务正确性的同义词。以上未测并发修改同一个实例、跨线程异步宿主回调、任意图规模或进程长期票号耗尽后的业务恢复。

## P20 · 三方差分与调度

[独立参考](oracle/README.md) 将模型与 V8 分进程执行。16 组共 9,921 条动作，两端吻合后，Go 驱动只读调用名、实例号、参数和需观察的字段，不读预期答案。P20 的序号从 1 计，0 表示运行前拒绝。P15-J 与 P16 旧日志按各自定义计数。[194 个进程](records/final/p20/comparison.csv) 含普通和诊断各一轮，190 通过、4 明确拒绝。每轮 16 份原件或变体 × 6 种 WasmGC 路径，另加 1 份 W-C 线性业务。

| 各模式每轮 | 通过 | 明确拒绝 | 实际执行证据边界 |
|---|---:|---|---|
| I | 14 | nodes 的 field[1]、objects 的 field[0] 隐式自引用 | 显式 rec 经解释执行。失败 start 无导出调用，单独记缺少入口观测 |
| J-I、J-C | 各 16 | 无 | 同一二进制选模式。诊断分别观察解释、原生入口，单列 host 调用和指令退出，未将 host 调用算成解释执行 |
| L-I、L-C、L-Q | 各 16 | 无 | 带 helper 的产物由真实回调栈核对。无回调的 numeric、cold 在 L-C 仅有 call engine，L-Q 仅有公开函数类型，不用来排名 |
| W-C | 1 | 不适用 | 同源线性产物。独立监听器确认 Wazevo，排除 nodes、WasmGC 专用 trap 和根实验 |

[拒绝及首差](records/final/p20/differences.json) · [逐次记录](records/final/p20/raw/) · [模型、V8 与原始错误](records/final/p20/oracle/raw/) · [比较器](compare.py)。拒绝发生在 type 解码阶段，原始引擎错误定位到字段，没有伪造缺失的 byte offset。来自 V8 的偏移按同一原件关联，不冒充其他引擎返回的位置。

### 业务、变体和实际差异

- 442 B 与 472 B 的前 1,602 项沿用 P14 的实例和参数，业务额度不足 147 项、非法参数 258 项。`work` 另有两次结果恰为 −1，故所有函数合并计数 149 会高估额度不足。额外读写与重建后，两份动作表分别长 1,742、1,746。
- 472 B 的第 1,603、1,609 项在实例 0 用 32、−1 访问数组，两次均为 bounds。L helper 报源偏移 351，与 [V8](records/final/p20/oracle/raw/trap.v8.json.gz) 的 `0x15f` 一致。随后写入、全部 32 个单元、同伴状态及重建再查均吻合。
- 两种 nodes 的前 514 项按 P16 顺序执行。返回 42，hash 从 123 到 1,295,462,523，连续 512 次 unreachable 不触发 phase、不改 hash，恢复到 −1,100,062,597。追加 8 项覆盖另一实例和重建，所以完整表每种是 522 项，其中 515 次陷阱。I 只接受显式编码，[P15-I 复跑](records/i-stress.log) 记录首次陷阱 2 根、第 511 次 1,022 根、最后 2 根、恢复后 0。J 的逻辑根与底层槽分列在 [P15-J](../direct/README.md#根与回收)。
- [变体](front/variants.go) 按类型化操作修改常数、数组长度与函数类型编号。倍率 1,664,525 改为 16,807 后独立重算工作结果。长度 32 改为 17 后业务返回 −1/−2 变为 80/850，剩余位置逐一核对。类型重排包含带参数 loop。handoff 检查别名、返回存活、空解引用和先写 51 再 trap 的可见性。
- [虚拟地址对照](records/final/p20/address/comparison.csv) 固定输入和顺序，重建操作是第 1,675 项。L-Q 在 24 GiB 上限下前 1,674 项通过，第三次预留失败。32 GiB 上限的完整序列通过。两组另跑独立映射追踪。[jit/wasm 的 memory 实现](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/rt/memory.go#L39-61) 每个 memory 预留 8 GiB 加一页，追踪值 8,590,000,128 B。地址预留与常驻页分列。关闭首个实例不意味着旧 memory 已可立即复用，此时宿主仍可能持有旧对象。不能由本例推断每次重建都需要三份永久内存。

### 调度与入口取消分别报告

[监督器](schedule.py)与[宿主](host/schedule.go.txt)分离。常规矩阵 676 个进程，52 个分组。每组两次请求 GC、两次运行中请求取消、一次预取消、八次普通长调用。工作量按模式校准，普通路径取各自长度的六分之一，开关先后交替。开销只在同模式同 P 同工作量比较，不跨模式排名。以下为[首轮汇总](records/final/schedule/summary.csv)，完成数为严格落在调用窗口内的两次外部 GC 中完成的次数。

| 模式 | P=1 整数循环，关闭 / 开启 | P=4 整数循环，关闭 / 开启 | 两种 P 的开启 / 关闭时长中位比 |
|---|---:|---:|---|
| I | 2 / 2 | 2 / 2 | 1.10、0.75 |
| J-I | 2 / 2 | 2 / 2 | 1.01、0.99 |
| J-C | 2 / 2 | 2 / 2 | 1.02、1.04 |
| W-C | 0 / 2 | 0 / 2 | 24.13、24.39 |
| L-I | 0 / 1 | 2 / 2 | 1.02、1.04 |
| L-C | 0 / 2 | 0 / 2 | 25.31、22.63 |
| L-Q | 0 / 0 | 2 / 2 | 0.98、0.93 |

- W-C、L-C 关闭检查时，单 P 下发起请求的 goroutine 在调用后才运行。四 P 下可以发起，但两次均在返回之后才完成。开启检查的整数循环代价较大。样本量有限，不能外推到其他程序。
- J 的长调用即使关闭 `WithCloseOnContextDone` 也可因取消返回错误，实例可以复用。开启后关闭并重建。I、W-C、三个 L 组关闭检查时继续正常返回。所有有覆盖的长调用开启检查后均能取消并重建。关闭作用与业务 trap 恢复分开测试。
- 六个执行引用负载的模式在两种 P 和开关状态下均观察到两次 GC 完成。L 的同一 dense 循环频繁往返 helper，J 也有分配与轮询路径。没有证据据此断言任一纯机器码循环具备任意位置的异步抢占。
- [额外 63 次预取消](records/final/short/results.csv) 中 20 次未满足入口即终止的条件。J-I、J-C 在本次 0、1、64、998、999、1,000、1,001、2,000 次循环仍完成，到 4,096 次观察到取消。L-Q 在 0、1、64、998 次仍完成，999 起在测点观察到取消。短调用的实际轮询还与路径有关，不推导固定阈值。要求请求进入时立即拒绝的宿主应显式检查上下文，并单独验证运行中取消和重建。

## 如何读计时数据

[P21 表格](SERIES.md) 使用 [bench.py](bench.py) 的工作量、顺序、准入和汇总。[timed.go.txt](host/timed.go.txt) 将计时截止点放在检查、格式化和结果输出之前。诊断进程与计时进程独立。各引擎输入与状态均在进程内重建，P16 的手写夹具不进业务排名。

- `cold_ns` 从外部启动进程前到 guest 首次结果，包含进程启动、读取文件和 runtime 初始化。用父子共享的实时时钟关联。`startup_ns` 截至进入 Go main。进程内其余阶段采用单调时间。
- `first_ns` 从 runtime 已创建、原始字节已在内存，到 `used(0)` 返回。`total_ns` 再含全部短操作和计算。W-C 读取事先构建好的线性产物。L 的 `decode_ns`、`lower_ns`、`bind_ns`、`host_ns`、`compile_ns`、`audit_ns` 和 `instantiate_ns` 均计入。公共 API 无法拆开的验证、后端编译与链接、实例化与 start 以各自调用整体计时。J 延迟编译或升层的工作落在实际触发的调用内。表内空白为不可拆或不适用。
- 每对独立进程使用同样的 `reserve(account,1,1000)`、`used(account)` 和 `work(4096,57+i)`。核对结果和各项摘要。`warm` 先执行 32 对短操作和 64 次计算，再计 1,024 对与 64 次。`cache` 先加载一次，命中 runtime 内本地 compiled module 表后，计来源摘要、查询、新实例与首次结果。引擎显式缓存下的再次 `CompileModule` 单列，不能由时长判断内部是否真正重用。
- `dense` 只计 `churn(4096,57)`，另验分配计数 8,192、校验和 17,244,160、最终环值 8,305 及清空。`trap` 计两次正常调用之间连续 512 次陷阱，保留错误引用到计时结束后核对。`ping` 计 16,384 次空回调所在的完整 guest 循环。它包含循环和适配器开销。三项都没有把一次性的准备时间混入批内时间。
- [127 份诊断](records/final/p21/eligibility.csv) 逐负载验证实际进入的引擎和函数。J 在命中入口之后记录原生、解释、OSR、恢复、调用及指令退出。W-C 独立监听，L 有真实 helper 调用栈。计时进程不装监听器或计数补丁，J 另在计时后读取已有统计。逐次表里的 `unverified` 表示没有在那个计时进程直接采栈，须沿 `proof` 列核对同负载证据，不表示该负载无诊断。不能保证每次执行的优化层完全一致。
