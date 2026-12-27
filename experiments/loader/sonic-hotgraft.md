# Go JIT 加载器调研 · Sonic 与 Hotgraft

[返回实验判据](README.md) · [后续本机实测](REPORT.md) · 2026-12-26 · Linux/amd64 · Go 1.27.5

**优先评估 Hotgraft 的内存链接器，用 Sonic 的 loader 单独验证函数注册。** 本仓库的编译器已经能生成 Go 包归档。Hotgraft 能读这种格式，解析符号和重定位，并将编译器生成的栈图交给 Go runtime。Sonic 的入口更靠后，调用方要先准备好机器码和函数元数据。

本文记录初次调研时掌握的源码、Hotgraft 的一个 CI job 和已保存的编译日志。后续在本机运行了 [Hotgraft](artifacts/p0/p0-hg.log) 和 [Sonic](artifacts/p0/p0-sonic.log) 的原版测试。P1–P7 采用另一份基于 pkujhd 的适配版，实测范围见[报告](REPORT.md)。

## 从输入判断复用边界

| 实现 | 接收或生成什么 | 本项目可以借鉴什么 |
| --- | --- | --- |
| [wazevo v1.12.0](https://github.com/wazero/wazero/blob/v1.12.0/internal/engine/wazevo/engine.go#L495-L542) | 从 Wasm 生成自己的 SSA、机器码和重定位记录 | [模块布局、地址修正和可执行内存保护](https://github.com/wazero/wazero/blob/v1.12.0/internal/engine/wazevo/engine.go#L371-L400)。其重定位器面向 wazevo 后端输出 |
| [Sonic `c5d2649`](https://github.com/bytedance/sonic/blob/c5d26496badb26bed65fb8cfefe9972cbeb06dc4/go.mod#L5-L14) 使用 [loader v0.5.3](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/loader_latest.go#L135-L162) | `Load(text, funcs, ...)` 接收机器码与函数描述 | 构造 PC 查询表、注册模块、返回函数入口，适合隔离 P2 的问题 |
| [Hotgraft `886d4d6`](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/HOTGRAFT.md#L1-L21) | 基于 `pkujhd/goloader@2695cfc`，读取 Go 编译器产出的目标文件 | 从指定函数出发，解析依赖并链接到宿主，覆盖 P1–P3 所需的多项机制 |

`mmap` 分配的是机器码所在的页。WasmGC 对象仍可由编译器生成的分配指令放在 Go 栈或 Go 堆上。GC 能否找到这些对象，取决于调用约定、栈图、写屏障和模块元数据。代码页由谁分配与对象由谁追踪是两个独立问题。

## 用现有 B.Eval 检查加载器

[宿主现在以 `-dynlink -pack` 编译 guest](https://github.com/xowenx/wasm-go-jit/blob/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d/experiments/compiler/host/main.go#L90-L125)。[样例 B 的汇编](https://github.com/xowenx/wasm-go-jit/blob/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d/experiments/compiler/artifacts/B.log#L122-L211)中，`Eval` 只有 179 字节，已经能区分单函数演示与实际需要的能力。

| 编译产物中的观察 | 对加载器的要求 |
| --- | --- |
| 在偏移 44、105、143 处，`PCDATA $1` 依次选择栈图 0、1、2 | 按调用点保留参数和局部变量的活跃指针信息 |
| `PCDATA $0` 在栈检查、写屏障和扩栈路径切换 | 保留编译器对异步抢占安全区间的标记 |
| `R_CALL` 指向 `runtime.mallocgcTinySC2`、`runtime.gcWriteBarrier2`、`runtime.morestack_noctxt` 等符号 | 在宿主内解析实际目标并检查调用距离 |
| `R_GOTPCREL` 引用 `Cell` 的类型及 `runtime.writeBarrier`，`R_PCREL` 引用静态数据 | 验证类型、数据和代码的相对位置，逐项检查重定位 |

这些记录只描述已保存的构建。去掉 `-dynlink` 后应重新生成清单，并保持其他条件不变，比较两组产物。

## Sonic 适合作为函数注册对照

[Unix 映射](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/mmap_unix.go#L26-L44)先分配 RW 页，写入后切换为 RX。[模块构造](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/moduledata.go#L225-L294)生成 `pctab`、`ftab`、`findfunctab` 和 `pclntable`，缓存函数元数据，再通过 [runtime 内部符号](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/stubs.go#L23-L28)和[模块链表](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/register.go#L26-L38)让 runtime 找到新函数。[TestLoad](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/loader_go117_test.go#L45-L138)展示了 Go 回调、强制 GC 和 `runtime.FuncForPC` 的组合。

验证时优先检查下面三项。

1. **栈图。** [LoadOne 和 LoadMany 共用的构造逻辑](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/loader_latest.go#L38-L79)把栈图索引固定为 0。底层 [Func](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/funcdata.go#L80-L109) 可以传入按 PC 变化的索引和多类函数数据。用后者测试 B.Eval 的三个调用点。另查栈对象记录的 GC 位图地址，Go 1.27.5 [通过模块的 rodata 基址解析它](https://github.com/golang/go/blob/go1.27.5/src/runtime/stack.go#L1370-L1404)。
2. **PC 表。** [Sonic 的编码器](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/pcdata.go#L69-L92)从值 `-1` 开始，跳过值差为零的项。[Go 编码器](https://github.com/golang/go/blob/go1.27.5/src/cmd/internal/obj/pcln.go#L38-L107)保留首项，[runtime 解码器](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L1283-L1306)也对首项特殊处理。按源码推演，B.Eval 的抢占表首段 `[0, 4)` 值为 `-1`，直接重编码可能把后续 `[4, 10)` 的 `-2` 扩展到入口。应逐 PC 比较原表和回读结果。此处尚无实际运行失败记录。
3. **抢占与写屏障。** Sonic 的 [amd64 JIT](https://github.com/bytedance/sonic/blob/c5d26496badb26bed65fb8cfefe9972cbeb06dc4/internal/jit/assembler_amd64.go#L219-L238) 与[解码器批量加载路径](https://github.com/bytedance/sonic/blob/c5d26496badb26bed65fb8cfefe9972cbeb06dc4/internal/decoder/jitdec/decoder.go#L43-L50)设置 `NoPreempt: true`，编码器还[显式生成写屏障](https://github.com/bytedance/sonic/blob/c5d26496badb26bed65fb8cfefe9972cbeb06dc4/internal/encoder/x86/asm_stubs_amd64_go121.go#L30-L52)。Wasm 长循环需要 P4 的单 P 抢占测试。切换一个布尔值无法代替[安全点、局部栈图和函数标记检查](https://github.com/golang/go/blob/go1.27.5/src/runtime/preempt.go#L426-L458)。

[按 PC 找到函数](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L858-L871)和[让 GC 扫描模块的全局数据](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L505-L556)是两项独立检查。Sonic 这条路径给 `gcdata` 和 `gcbss` 设置了占位地址。带指针的模块全局变量需要额外验证。

## Hotgraft 更接近现有编译产物

先评估 `internal/goloader`，把文件监听、调试器、改写旧函数入口和进程重启留在实验之外。当前宿主已有[原子发布入口](https://github.com/xowenx/wasm-go-jit/blob/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d/experiments/compiler/host/main.go#L55-L61)，可以让旧调用继续持有旧版本。

| 环节 | 源码证据 | 复用时要验证的边界 |
| --- | --- | --- |
| 读取目标文件 | [Symbols](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/obj/readobj.1.16.go#L93-L149) 打开文件并解析归档，内部再调用 `goobj.NewReaderFromBytes` | 现有 [archive.Parse](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/toolchain/archive/archive.go#L237-L255) 接收 `*os.File`。P1 验证从内存读取 `.a`，必要时单独测试归档内的 Go Object |
| 选取符号 | [ReadObjFuncs](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/hotgraft.go#L21-L58) 只加载指定函数及其依赖，优先复用宿主已有符号 | 检查类型身份、宿主符号表和缺失符号。确认新入口确实来自新代码区 |
| 重定位 | [relocate](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/relocate.go#L335-L391) 包含 `R_CALL`、`R_PCREL`、`R_GOTPCREL` 等分支 | 对照 B 的每一项。存在对应分支仅说明值得试验 |
| 栈帧和 GC | [读取 PC 表](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/ld.go#L375-L415)、[修正栈对象记录](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/stackobject/stackobject.go#L46-L65)，[构造模块](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/ld.go#L509-L590)时生成 GC 数据并注册类型和 itab | 复测递归、回溯、panic、唯一强引用、并发标记和长循环抢占 |
| Go 版本适配 | [toolchain 生成器说明](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/toolchain/README.md#L1-L34)区分格式读取器与各版本的符号、重定位、ABI 表 | 固定 Go 1.27.5，检查 [moduledata 布局](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/module.1.27.go#L45-L103)。每次升级比较生成结果并复跑测试 |

### 哪些结果有外部证据

2026-12-26 的 [Hotgraft CI job 160756925715](https://github.com/hamdiwanis/hotgraft/actions/runs/51993486290/job/160756925715) 在 `886d4d6` 上报告 `go1.27.5 linux/amd64`、`CGO_ENABLED=1`。通过的用例包括 `TestApply/stack_growth`、`TestApply/recover`、`TestApply/method_through_an_interface`、`TestApplyClosures`、`TestApplyBusy` 和 `TestPoolFull`。其中[栈增长用例](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/agent/agent_test.go#L193-L219)递归 2,000 层，在[递归底部触发 GC](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/testprog/testprog.go#L165-L174)。

[CI 的无 CGO 检查](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/.github/workflows/ci.yml#L72-L75)构建的是 `cmd/hgo`。纯 Go 对象没有 C 导入时，[加载器跳过动态库解析](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/addcgosymbol.go#L12-L26)，因此 Linux 上值得实测无 CGO 的宿主。该实验必须在目标宿主内调用动态函数并校验返回值。

### 直接采用的限制

- **构建与部署。** [开发模式](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/docs/internals/how-it-works.md#L7-L18)禁用内联，保留符号表并设置 `-checklinkname=0`。它调用[外部编译器](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/docs/internals/how-it-works.md#L34-L40)。抽离 loader 后，分别测试默认内联、默认链接检查和裁剪符号的影响。缺少 runtime 私有符号时记录首个失败点。
- **代码页权限。** [48 MiB 代码池](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/mmap/pool.go#L15-L42)在宿主 BSS 预留靠近宿主代码的地址空间，让直接调用尽量处于可达范围内（amd64 约 ±2 GiB，arm64 约 ±128 MiB）。项目记录过[远调用改写干扰抢占和扩栈](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/mmap/near.go#L13-L24)的案例。[Linux 实现](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/mmap/pool_linux.go#L7-L19)映射 RWX 页。候选实现优先尝试近地址分配和按页 RW → RX，在发布前完成重定位，验证任何时刻代码页均不同时可写和可执行。
- **生命周期。** [agent 保留旧版本](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/agent/agent.go#L111-L123)，池满后请求重启。即使底层有 [`Unload`](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/ld.go#L735-L743)，Linux 的 [Munmap](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/mmap/mmap_linux_amd64.go#L24-L32) 也跳过池内代码。池外数据和 runtime 元数据仍可能增长。P6 需分别测量这些开销，并验证达到上限时拒绝新版本仍能继续服务。
- **依赖与许可证。** 受 Go 的 `internal` 包规则限制，本仓库无法直接导入 Hotgraft 的 `internal/goloader`。若后续抽取代码，应固定来源和修改清单，依照 [NOTICE](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/NOTICE#L4-L18) 保留 [goloader 的 Apache-2.0 许可](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/LICENSE)及 Go 工具链和 x86 解码器的 BSD 声明。Sonic 仓库采用 [Apache-2.0](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/LICENSE)。本次调研只引用源码，未引入依赖。

## 建议的验证顺序

先把 guest 的 `.a → cmd/link → .so → plugin.Open` 替换为 `.a → 内存链接 → runtime 注册 → 入口发布`。用预生成归档隔离加载成本，单独计量首次解析宿主符号和后续加载。编译器自身依赖的 `ircompile.so` 留到 P5 验证。

| 阶段 | 拟验证的内容 |
| --- | --- |
| P0 | 复现 Hotgraft 原始加载测试和 Sonic 的 `TestLoad`。保留其余两个 goloader 项目作为对照，记录宿主构建参数、所需补丁和首次失败位置 |
| P1–P2 | 先用普通 Go 整数函数测试归档字节输入、重定位和入口发布，再让动态函数调用宿主、扩栈并跨帧恢复 panic。用 Sonic 隔离注册环节 |
| P3–P4 | 用当前编译器预生成 B 的归档，验证实际产物的兼容性，检查栈图、写屏障和安全点。B 有全局强引用，仍需独立的唯一栈根样例和无回调的长循环 |
| P5 | 将编译器纳入宿主，直接传递目标文件字节。分别证明 guest 和编译器两处插件依赖已消除，并验证重复编译和错误恢复 |
| P6–P7 | 先量化有界驻留并单独评估安全卸载，再重放 A/B/C、旧 B 与新 C 并存及缓存命中。按原计划比较冷启动、未命中加载、执行与驻留成本 |

[原有测量](../compiler/artifacts/summary.txt)中，外部链接占进程内编译器插件路径上 A/B/C 三阶段累计耗时的 95.3%。这是优先研究加载的理由。[后续配对结果](REPORT.md#主测结果)计入了新路径的符号解析、重定位、注册和发布成本，首次建立宿主符号表的开销在冷启动中单列。
