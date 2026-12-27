# P15-J、P16、P21 · 驻留与缓存

**复用同一个 compiled module 是六组都能避免重复准备的办法。** 对 L-Q，模块数有界仍不够，必须同时限制 host 重注册和同键并发冷 miss。L-Q 这两条路径都会重复 Link，关闭和 GC 后代码仍在。无法控制发布总数或轮换进程时，不建议持续加载。J-C 的代码预算会拒绝编译、触发淘汰，但表开销可以单独超过限额。Wazevo 的关闭时点与映射释放时点不同，显式缓存仍活着时，关闭顺序也会影响留存。

2026-12-27 UTC 在 Linux/amd64、Go 1.27.5、CGO 关闭的环境验证了 200 个独立驻留进程、5,759 个阶段快照，另有 1 个预期拒绝。所有正常组都按计划数量停止。结果来自[基础 36 组](records/basic/runs.csv)、[扩展 138 组](records/extended/runs.csv)和[无引擎探针复核 26 组](records/plain/runs.csv)。下文只判断这些输入和生命周期的资源行为，不判断执行速度、完整 WasmGC 语义或原生执行覆盖。darwin/arm64 未测。

## P15-J 与 P16 基础矩阵

每项 12 份。表中前五列为实际 guest 模块准备次数。每一列分别起进程。后两列为 12 个不同模块相对活对照的匿名可执行映射增量，单位 KiB。

| 模式与输入 | 复用一份 | 同字节默认 | 同字节显式缓存 | 逐次关闭默认 | 逐次关闭显式缓存 | 默认加载 → 丢引用和 GC | 显式缓存仍在 → 关闭缓存并 GC |
|---|---:|---:|---:|---:|---:|---:|---:|
| J-I · 442 B | 1 | 12 | 1 | 12 | 1 | 0 → 0 | 0 → 0 |
| J-C · 442 B | 1 | 12 | 1 | 12 | 1 | 96 → 0 | 96 → 0 |
| W-C · 2,086 B | 1 | 1 | 1 | 12 | 12 | 196 → 0 | 196 → 0 |
| L-I · 322 B | 1 | 1 | 1 | 12 | 12 | 0 → 0 | 0 → 0 |
| L-C · 322 B | 1 | 1 | 1 | 12 | 12 | 108 → 0 | 12 → 0 |
| L-Q · 322 B | 1 | 1 | 1 | 1 | 1 | 56 → 56 | 56 → 56 |

- `reuse` 仅一次 `CompileModule` 后实例化 12 次。`same` 与 `cached` 用相同字节请求 12 次，保留每个句柄和实例。`cycle` 与扩展组的 `cached-cycle` 每次先关闭实例及 compiled module、丢引用再等待 GC，runtime 不变。J-C 默认同字节准备了 12 份代码，编译 48 个函数体，显式缓存降至 1 份、4 个函数体。无探针复核映射从 96 KiB 降至 8 KiB。
- `distinct` 与 `cached-distinct` 分别用默认和显式缓存，改变已执行的常量。六组都准备 12 次。关闭实例、compiled module、runtime 后继续持有宿主引用并 GC，默认组映射增量与加载时相同。表中默认组在 `dropped-gc` 时丢掉这些引用，显式组在同阶段仍保留缓存，直到 `released-gc` 才关闭并丢弃缓存。J-C 与 Wazevo 的最终归零均有成功解映射计数。无探针复核六个默认组得到相同的加载和释放映射值。
- L 组先编译两个 host 模块 `env` 和 `heap`。常规 L-Q 组含两次 host Link，每次新增 4 KiB。12 个不同 guest 又各 Link 一次，共 14 次。L-Q 最终 RSS 可比基线低 712 KiB，同时新增的 56 KiB 可执行映射仍在。单看 RSS 变化无法判断代码是否卸载。

## P21 · 不同模块的增长

![64 个模块的可执行映射、Go 堆、RSS 与累计分配](records/extended/growth.svg)

每组单个新进程，保留 64 份不同字节及其活实例。前四个数值列均为相对活对照的增量，单位 KiB。单份均值从 `host` 之后起算。末列是包含活对照及宿主开销的进程绝对值。每一步的原值、差额和累计值见[阶段明细](records/extended/stages.csv.gz)。

| 模式 | 映射，host 后 → 加载 → 释放 | 每份映射均值 | RSS，加载 → 释放 | 释放后 HeapAlloc | 采样堆峰值 / VmHWM，MiB |
|---|---:|---:|---:|---:|---:|
| J-I | 0 → 0 → 0 | 0 | 1,936 → 1,612 | 4.53 | 6.25 / 8.17 |
| J-C | 0 → 512 → 0 | 8 | 36,256 → 2,312 | 25.55 | 6.48 / 43.02 |
| W-C | 4 → 1,028 → 0 | 16 | 10,408 → 2,336 | 22.59 | 8.35 / 16.88 |
| L-I | 0 → 0 → 0 | 0 | 3,060 → 756 | 9.14 | 2.88 / 9.14 |
| L-C | 12 → 524 → 0 | 8 | 5,792 → 1,676 | 13.44 | 3.29 / 12.15 |
| L-Q | 8 → 264 → 264 | 4 | 5,820 → 3,160 | 232.31 | 4.00 / 17.89 |

J-C 本组在释放后累计解映射 64 MiB 的 arena 预留地址范围，曾可执行的页只有其中一部分。W-C 和 L-C 分别解映射 1,028 和 524 KiB。L-Q 的 66 次 Link 含 2 个 host 和 64 个 guest，余下 264 KiB 只是可执行部分，另有 data、元数据等成本。此斜率限这些小模块和 4 KiB 页。不同输入的数值不能用来推断同一后端替换后的收益。

### J-C 表、回退和复用

- [零调用对照](records/extended/raw/J-C.tables.64.w1.1.json.gz)设置 `WithJITMemoryLimit(32768)`，只准备不同的 compiled module，不实例化被测组。目标预算的 `Held()` 每份增加 616 B。第 53、54、64 份分别为 32,648、33,264、39,424 B。相对活对照无新增函数体编译、解释或可执行映射。源码在[加入预算](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_mem.go#L131-L151)时对包含表的占用直接 [charge](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jitbudget.go#L49-L68)，这一步允许超过限额。
- [压力组](records/extended/raw/J-C.budget.36.w1.1.json.gz)预算同上，调用 36 个不同模块，每 5 份间隔 160 ms 让冷代码自然老化。本次第 5 份有 2 次预算拒绝，第 6 份累计淘汰 6 次，第 7 份记账 33,016 B，采样最高 34,944 B。含首实例复查累计编译 42 个函数体、解释准备 105 次、预算拒绝 105 次、淘汰 35 次。至 `loaded` 有 2,883,584 B 成功转为 PROT_NONE，尚无解映射。[试跑](records/pilot/first-budget.json.gz)在第 8 份才超限。时间和调度会改变触发点。
- [轮换组](records/extended/raw/J-C.rotate.2.w1.1.json.gz)用 11,000 B 预算，初始 2 份加载后每 160 ms 交替复查，共 8 次。至第二次复查，编译数从 6 增至 8，淘汰 2 次，空闲段复用 1,472 B，记账 10,448 B。此时无 decommit 或解映射。导出结果、各实例累计余额仍正确。`Reused` 是命中空闲段的申请字节，`Decommit` 只确认权限切换，[内核丢页请求](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/memory_unix.go#L27-L58)的结果不可据此确定。

### Wazevo 缓存与关闭顺序

显式缓存、16 个不同 guest。正序先关闭 guest 的 compiled module，再关 host。逆序反转整个序列。两种顺序均先关闭实例。诊断和无引擎探针各跑 3 个进程，表中映射值两批均 3/3 一致。只读探针在有序列表逻辑长度归零时，计底层数组中仍可见的不同对象数。它不清理数组。

| 模式 | 正序尾部 guest / host | 逆序尾部 guest / host | 缓存仍存活的映射 KiB，正 / 逆 | 释放缓存并 GC 后 KiB |
|---|---:|---:|---:|---:|
| W-C | 16 / 0 | 1 / 0 | 260 / 20 | 0 |
| L-C | 0 / 2 | 1 / 1 | 12 / 16 | 0 |

[删除逻辑](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L662-L702)移位再缩短切片，未清空原末项。即使索引表已删除键，底层数组仍可能保留对象。计数和映射值与该机制相符。实际解映射依赖 [finalizer](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L905-L932)，四轮 GC 只是本次观测窗口。逆序对两份输入的影响方向不同，没有普适的关闭顺序或同步释放保证。

### 同键并发和 host 重注册

先串行注册需要的 host。每批 8 个 goroutine 在同一屏障起跑，请求同一字节码。全部编译返回后串行实例化、调用和关闭，避免实例创建互相干扰。并发组各跑 3 个新进程。表中每项是三次实际 guest 准备数，单 worker 默认设置，顺序与 `rep` 一致。

| 模式 | 单 runtime 默认 | 单 runtime 显式缓存 | 8 个 runtime 共用显式缓存 | 8 个独立缓存 | 单 runtime 请求合并 |
|---|---|---|---|---|---|
| J-I | 8,8,8 | 1,1,3 | 1,2,1 | 8,8,8 | 1,1,1 |
| J-C | 8,8,8 | 1,1,2 | 2,1,1 | 8,8,8 | 1,1,1 |
| W-C | 5,4,7 | 6,5,5 | 7,7,5 | 8,8,8 | 1,1,1 |
| L-I | 1,1,2 | 1,2,1 | 2,2,2 | 8,8,8 | 1,1,1 |
| L-C | 4,3,2 | 4,5,4 | 6,2,5 | 8,8,8 | 1,1,1 |
| L-Q | 8,8,8 | 8,8,8 | 8,8,1 | 8,8,8 | 1,1,1 |

- 顺序提交 8 个 runtime 时，各组共享缓存只准备 1 次，独立缓存均为 8 次。并发时有重复工作，显式共享缓存仍只写一次。J-C 显式共享时即使多个请求构造了候选代码对象，最终仍只新增 4 个原生函数体。合并用单批次 `sync.OnceValues`，只在同一个 runtime 内共享返回的 compiled module，不跨 runtime 借用句柄。
- L-Q [查询和二次检查缓存](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/runtime.go#L126-165)之间执行了 [Link](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/internal/compiler/compiler.go#L262-276)。单 runtime 显式缓存三批各有 8 次 guest Link 成功、1 次写缓存、2 次 host Link，最终保留 40 KiB。合并后各为 1、1、2 次，保留 12 KiB。无引擎探针的三批分别复现 40 和 12 KiB。共享缓存的 8 个 runtime 还各自注册 host，串行为 68 KiB，并发为 96、96、68 KiB。独立缓存为 96 KiB。
- `hosts` 保持一份 guest compiled module，关闭旧实例和 host 模块后重复注册同名 `env` 与 `heap`，共 16 轮。L-I、L-C、L-Q 各准备 32 份 host、1 份 guest。L-Q [host 编译](https://gitlab.com/cznic/jit/-/blob/ba35f51739f5b12e462ed8e5950e118d1fa30435/wasm/host.go#L273-311)不走 guest 缓存，33 次 Link 后保留 132 KiB。L-C 加载完为 140 KiB，强持已关闭对象并 GC 后为 20 KiB，丢引用后为零。L-I 无新增匿名可执行页。

### L-Q 编译单元与工作区

小夹具一个 guest 只有 1 个 translation unit，配置 4 个 worker 无法说明单模块并行收益。另用 [pressure.py](pressure.py) 在同一普通 Wasm 的末尾添加 640 个数值函数，每个 400 条 `i32.add`，再导出逐个调用它们的 `bulk`。输入 775,901 B，SHA-256 为 `73dbcaa813730cba0ec15ba5303f2691e838273257b5423b3b18b5f86b1ded44`。复核原 `probe` 及新增导出的模 2³² 结果。只经 jit/wasm API 送入 Wasm。无自建 QBE IR、汇编、入口地址转换、指针图或 runtime 改动。

| 大输入，单请求 | guest 单元 / Link | 并行在途单元峰值 | 指令缓冲占用峰值 MiB | HeapAlloc 采样峰值 B | VmHWM B | 最终新增可执行 KiB |
|---|---:|---:|---:|---:|---:|---:|
| 默认 1 worker | 2 / 1 | 1 | 32 | 79,885,512 | 268,222,464 | 616 |
| 4 workers | 2 / 1 | 2 | 64 | 136,225,160 | 344,932,352 | 616 |

用 `experimental.WithCompilationWorkers` 设置 guest 编译选项。两次各有 2 个 host 单元、2 次 host Link。小夹具 8 请求同键并发时，即使默认每个请求只用 1 个 worker，三次指令缓冲峰值都达到 160 MiB。4 workers 组为 192、224、160 MiB。按成功申请和归还的 32 MiB 指令缓冲计算逻辑占用，包含堆外虚拟地址空间，无法据此导出物理页数。单元在途反映编译调用区间重叠，未测硬件实际并行度和时间收益。

首次扩展时误用了文本表示的类型编号 0，[保留的拒绝记录](records/pilot/wrong-type.json.gz)及[正式重放](records/extended/wrong-type.json.gz)均指向 `invalid module: offset 0x3d2: unknown local 0`。出错输入 SHA-256 为 `75e7f1cb3b67e3869174c8a503b062a1049abe1881e8fd3d1f4188116f9d9dfa`。发生在 guest-0 的首次 `CompileModule` 内、实例化前、调用数为零。宿主将返回错误转为 panic 退出。原 322 B 夹具的二进制类型索引中 `(i32,i32) → i32` 是 2，已改为解析类型向量选取。

### 可执行文件体积

[逐个二进制的 SHA-256 和字节数](records/extended/sizes.csv)。各使用同一 [最小宿主](minimal/main.go)和同一普通 Wasm 的 `env.add` 导入，走真实导入注册和导出调用。参数 4,294,967,294 应返回 4,294,967,295。空宿主同样读取输入、解析参数和校验，直接调用 Go 回调。三套 consumer 中空宿主按相同构建设置得到相同 SHA-256。数值单位为 B。

| 链入的依赖 | 普通构建 | 比空宿主增加 | `-s -w` | 比空宿主增加 |
|---|---:|---:|---:|---:|
| 空宿主 | 2,475,954 | 0 | 1,597,600 | 0 |
| 官方 wazero | 7,362,528 | 4,886,574 | 4,878,496 | 3,280,896 |
| P15-I fork | 7,581,754 | 5,105,800 | 5,025,952 | 3,428,352 |
| go-quickjs/wasm | 9,835,325 | 7,359,371 | 6,574,240 | 4,976,640 |
| jit/wasm | 12,513,040 | 10,037,086 | 8,732,832 | 7,135,232 |

统一 `-trimpath -buildvcs=false -pgo=off -tags=quickjs_jit`，`-mod=readonly`，无探针。官方和 J 各在同一二进制验证解释和编译入口。I 只跑解释入口，沿用[历史依赖和 replace](../interpreter/go.mod)，仅在临时副本统一 consumer 名与 Go directive。QBE 只跑编译入口。这里度量链接引擎和最小调用路径的边际体积，不含 P17 后的前端和完整 helper，不估计相对 G 的比例。

## 观测口径与复核

### 输入与活对照

[输入清单和原件摘要](run.py)锁定 J 为 [442 B 原件](../../loader/next/artifacts/p14/original.wasm)，W 为 [2,086 B 线性产物](../../syscall/wasm/limit.wasm)，L 为 [322 B 旧夹具](../../shadow-stack/lowered.wasm)。[变体和调用检查](host/fixture.go)在 code 段定位唯一 `i32.const 1013904223`，三种输入中的操作数起始偏移依次为 139、1,688、163。不同模块第 i 份从 0 起加 i，仍用 5 B signed LEB，首份原样。每份记录摘要、编号、偏移、实例、调用序号和结果。Go 用逐步递推核算，[Python](summary.py)独立按仿射变换复合重建摘要和期望值。

- J 与 W 检查 `used(0)`、`reserve(0,1,10000)` 和更新后的余额，再调用 `work(31,57)`，验证不同常量造成的可见结果。
- L 用清单相同的六个导入，每次通过 context 传入新帧，从[旧实现](../../shadow-stack/heap.go)按锁定摘要抽取 Go 对象和槽逻辑。验证 `probe(31,0)` 返回 42、phase 1–6、分配两个节点、结束时临时槽已空，hash 从 123 开始每次做 3 × 31 步。仅作为驻留期间的活性和隔离检查，完整 ABI、trap 及根验证另列。
- [阶段实现](host/main.go)先在独立 runtime 启动长期活实例。每次标有 GC 的窗口做 4 轮 `runtime.GC`，每轮后等待 4 ms。对照先调用，再 GC 得到 `baseline`。目标另建 runtime 和可选 cache，在 `runtime`、`host`、首次或并发编译、逐个 `load` 后采样，有存活目标时复查首实例。之后在下列阶段逐次调用活对照并核对其连续状态。

| 阶段 | 本次变更与仍持有的引用 |
|---|---|
| `loaded` | 常规组仍持有被测实例、compiled module、runtime。逐次关闭组已在每轮 `cycle-closed` 释放被测 guest |
| `instances-closed`、`compiled-closed`、`runtimes-closed` | 依次关闭上述三层，检查返回错误和实例关闭状态 |
| `held-gc` | 用 `runtime.KeepAlive` 保持上述已关闭对象可达 |
| `dropped-gc` | 释放这批宿主引用，显式 cache 仍可达 |
| `cache-closed`、`released-gc` | 先关闭 cache，再释放 cache 引用并等待 GC |
| `control-checked` | 重新调用活对照，未追加 GC |
| `control-released` | 最后才关闭对照、释放并 GC，此行无控制调用 |

初版在 GC 后才调用对照，[试跑](records/pilot/interpreter-control-before-order-fix.json.gz)混入了对照调用的临时分配。现统一各 GC 阶段为先调用后 GC。J-I 基础 `distinct` 组的 `released-gc` 比基线多 4,416 B 堆，紧接着仅复查对照的 `control-checked` 为多 406,400 B。早期错误类型试跑的 `call=1` 也属于宿主事先写入的定位标签，已改成在编译和实例化时明确写 `call=0`，正式重放验证实际拒绝点。另一次[检查器试跑](records/pilot/first-instance-check.log.gz)把重注册组的首个存活实例误认作 guest-0。该组每轮都会关闭旧实例，最后只剩 guest-15。已按生命周期严格复核实例编号，并为两种情况加入错号测试。pilot 只作诊断历史，不计入合格组。

### 计数与资源边界

1. [构建脚本](build.py)用独立临时 Go module 和 [mod/sum 锁](locks)，执行 `go mod verify`、`go mod tidy -diff`、依赖图检查、测试和 vet。J-I 与 J-C 使用同一带 `quickjs_jit` 标签的二进制，官方 W-C、L-I、L-C 共用另一二进制，L-Q 独立。版本见 [J](records/basic/quick/download.json)、[官方 wazero](records/basic/wazero/download.json)、[jit/wasm](records/basic/qbe/download.json)及[传递依赖](records/basic/qbe/modules.log)。`go version -m`、各二进制 SHA 和命令均随批保存。起始提交 `f5fe28dd`，各批运行时 HEAD 另记于 `environment.json`。
2. [诊断探针](probes.py)只给临时 vendor 副本加入读数和事件计数，前后文件摘要见各组 `instrumented.json`。无引擎探针组直接使用只读依赖和相同宿主，仍有阶段检查、GC 与外部跟踪。两种构建均不得用于速度排名。
3. `GuestCompile`、`HostCompile` 计越过首次缓存检查后的候选准备，J 是构造代码对象，官方引擎是解释器转码或 Wazevo 编译，L-Q 是进入编译函数。`Store` 计实际写缓存的次数。J 的 `Compiled`、`Interpreted`、`Refused.budget`、`Dropped` 来自全进程 `ReadJITStats`，不能由此推断具体调用的全程原生覆盖。`Held` 累加全部预算，`TargetHeld` 直接读取第一个被测 runtime 对应预算，`BudgetMax` 是其采样峰值。`budget=0` 表示未覆盖默认值，J-C 默认为 64 MiB。Wazevo 的 `LastTail*` 只用于单引擎正逆序对照。
4. L-Q 分列 host 和 guest 的单元数、编译器生成的 IL 长度、在途峰值、Link 调用和成功返回。对这批都含代码的输入，成功 Link 按[永久发布契约](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/api.go#L154-168)作为[运行时注册](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/internal/loader/module_go127.go#L39-66)的代理。未直接遍历 Go runtime 模块表，也不把映射段数换算成注册数。其余模式无相同 Link 指标。
5. [外部监督](supervise.py)使用 `RLIMIT_AS=2 GiB`、`RLIMIT_CPU=45 s`、墙时 60 s、`GOMAXPROCS=4`、`GOMEMLIMIT=384MiB`。每个检查点从 procfs 核对进程 RSS 和 VmHWM 不超过 512 MiB。512 MiB 属于离散检查，地址空间限制由内核执行，Go 软限额不覆盖所有堆外内存。guest 进程的 PATH 为 `/nonexistent`。依赖图排除 plugin、runtime/cgo、cmd/compile、cmd/link，`strace -f -e trace=%process` 要求仅一次 execve，后续只允许线程创建。
6. `Heap` 为 `HeapAlloc`，`TotalAlloc` 是累计分配，`ProcHWM` 为观察到的最高 VmHWM。堆及 RSS 采样峰值可能遗漏两次采样间的尖峰。RSS 取 smaps 各段之和，`ExecAnon` 为匿名可执行段地址范围之和，`ExecAnonRSS` 为其中驻留字节，保留每段权限和范围。`Unmapped` 只计引擎成功解映射的字节，Wazevo 按页取整。采样包含诊断、序列化和活对照的影响。

### 验收状态

| 项目 | 结论 |
|---|---|
| 200 个正常进程的输入、调用、关闭、活对照和进程检查 | 通过，见[离线验证日志](records/checks.log) |
| 错误类型编号的扩展 Wasm | 明确拒绝，正式重放止于首次 guest 编译验证 |
| J-C 表开销也受硬上限约束、同键缓存可避免重复 Link、关闭即释放映射 | 三项假设均被反例否定 |
| 不限模块的长期稳态、其他平台、真实 Go runtime 注册表计数、连续堆峰值 | 未测，分别保留有界增长、Link 成功数和阶段样本 |

### 复跑与查证

从仓库根目录运行。需要 Linux/amd64、4 KiB 页、Go 1.27.5、Python 3.12、git、可读取目标 procfs、strace 和已缓存或可下载的锁定依赖。输出路径必须是尚不存在的绝对目录。离线复核只需仓库及 Python 标准库。

```sh
d=experiments/wasmgc/residency
out=$(mktemp -d)
python3 -B "$d/run.py" --out "$out/all"
python3 -B "$d/summary.py" --check "$out/all"

# 按交付批次分开执行
python3 -B "$d/run.py" --out "$out/p15j" --suite basic --modes J-I J-C
python3 -B "$d/run.py" --out "$out/p16" --suite basic --modes W-C L-I L-C L-Q
python3 -B "$d/run.py" --out "$out/p21" --suite extended
python3 -B "$d/run.py" --out "$out/plain" --suite plain

# 只读重算归档并验证负对照
python3 -B "$d/summary.py" --check "$d/records/basic"
python3 -B "$d/summary.py" --check "$d/records/extended"
python3 -B "$d/summary.py" --check "$d/records/plain"
python3 -B "$d/test_records.py"
```

默认 `all` 包括基础和扩展，并在其 `plain/` 下生成无探针对照。复算时省略 `--check` 会重写指定目录的派生表、检查和图。若不能使用 strace，可显式 `--no-trace`，此时仅保留依赖图等证据，`process_trace` 为 false。归档三批均开启跟踪。

每个 `raw/<模式>.<场景>.<数量>.w<worker>.<重复号>.json.gz` 保存计划、命令、阶段 JSON、procfs 摘要、进程跟踪、stderr、退出码与停止原因。`runs.csv` 用 file 指向该记录，阶段列和累计编译、链接数扣除活对照，峰值列为绝对值。`stages.csv.gz` 含原值，`*Delta` 相对 baseline，`*Step` 对比前一次 load 或首次的 host，故并发组第一步已含整批编译。内存单位均为 B。CSV 不适用或未插桩的计数留空，不能把原始通用结构中的占位零当成实测值。L-Q 对照自身的 3 次 Link 和 12 KiB 留存在扣除基线后不再重复计入。
