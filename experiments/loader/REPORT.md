# Go 动态加载与 WasmGC · P0–P7 实测

[实验判据](README.md) · [Sonic 与 Hotgraft 源码调研](sonic-hotgraft.md) · [复跑方法](repro/README.md) · [数据说明](artifacts/README.md)

**在受信任的固定样例上，可继续试验可选 GoEngine。需要在线卸载或无限热更新的部署仍受阻。** 3 份固定输入通过了进程内编译、内存加载和 runtime 注册。最大未决项是代码生命周期。若目标仅为在 Go 进程中运行 WasmGC，已有社区实现值得先测真实业务样例。若必须复用 Go 的逃逸分析、普通 Go 调用栈和无轮询抢占，这组实验有独立价值。

评估日期为 2026-12-26 UTC。实验基于[原始提案 21bfffe](https://github.com/xowenx/wasm-go-jit/commit/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d) 和 [P0–P7 判据](https://github.com/xowenx/wasm-go-jit/blob/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d/experiments/loader/README.md#L18-L121)。基准提交只包含计划。实测在独立目录执行，未修改系统 GOROOT。后续[源码调研](sonic-hotgraft.md)补入 Hotgraft 和 Sonic 两个优先候选。下面分别给出上游原版测试、局部适配和端到端结果。所有数据均限 Linux/amd64 与标明的工具链版本。

| POC | 当前判定 | 决定是否继续的证据 |
|---|---|---|
| P0 选型 | 局部适配 | 两个 goloader 在目标配置原样失败。Hotgraft 与 Sonic 的原版测试通过。P1–P7 使用 pkujhd 的隔离适配版 |
| P1 整数加载 | 样例通过 | 两个版本各 4,106 个同源输入一致，6 类负例显式拒绝 |
| P2 回溯与异常 | 修复后通过 | 递归、扩栈、defer 顺序、panic 跨帧与重入正确。P7 又暴露了另一处元数据错误 |
| P3 GC | 受控样例通过 | 独立根保活、提前失效对照、释放后回收与标记期写入均实测。写屏障的单独因果作用未隔离 |
| P4 抢占 | 无调用整数循环通过 | 单 P 长循环中 GC 返回后仍能看到动态循环在运行。短循环不保证 GC 在返回前完成 |
| P5 进程内编译 | 固定前端串行通过 | 256/256 归档逐字节相同，6 类 24 次错误均可返回并继续 |
| P6 生命周期 | 发布与有界驻留通过，卸载未解决 | 保留旧调用、旧函数值与旧元数据。到限拒绝，尚无安全回收协议或总 RSS 硬上限 |
| P7 端到端 | 语义、分配和中位数目标通过 | 同输入配对比较，已初始化宿主的未缓存模块就绪中位数约 5–6 ms，启动到首次结果中位数约 67–75 ms。尾延迟见下表 |

从仓库根目录运行 `make loader-check` 可离线核对已保存的样本。完整复跑用 `make loader`。第三轮修复版中，已初始化宿主首次加载 A/B/C 的就绪中位数为 **5.41 / 5.46 / 5.08 ms**，p95 为 **10.52 / 9.50 / 8.76 ms**。三轮分开统计，避免混合不同的构建。

## 社区里的可比实现

下表列出实际运行同批 A/B/C 的外部引擎。三个输入分别为 121、125、125 字节，按完整 SHA-256 核对。各引擎独立运行。对能执行的路径检查初始化陷阱、回调次数、首次求值后强制 GC、负数、回绕和实例隔离。这里没有测它们的吞吐或推断它们支持本实验的 Go ABI。

| 固定版本 | 本机结果 | 可以复用的经验及差异 |
|---|---|---|
| [go-quickjs 2bbdfa8](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_gc.go#L121-L132) | [解释器](artifacts/p7/p7-community-quick-interpreter.log)和[启用 quickjs_jit 的编译模式](artifacts/p7/p7-community-quick-compiler.log)各通过 3/3。每模块编译计数增加 3，解释器编译计数和逐指令回退计数增量均为 0，没有拒绝记录 | 最接近可直接试用的 WasmGC 原生路径。它使用 [Go 可见的引用槽](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs.go#L10-L19)和[显式轮询](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/README.md#L553-L560)。仅指定 Compiler 模式可能回退，故另查 JIT 计数。计数不排除调用 Go helper |
| [wazero PR #2494](https://github.com/wazero/wazero/pull/2494) 的 [d50c79c](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/experimental/features.go#L41-L50)，核查时仍 open | 打开 CoreFeaturesGC 后[解释器 3/3](artifacts/p7/p7-community-wgc-interpreter.log)，[wazevo 3/3 明确拒绝](artifacts/p7/p7-community-wgc-compiler.log) | 可作为 Go 侧语义对照。[编译器限制](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/internal/engine/wazevo/engine.go#L145-L155)有明文检查。此 PR 与目标仓库调度实验使用的 PR #2533 不同 |
| [wazero v1.12.0](https://github.com/wazero/wazero/blob/v1.12.0/internal/wasm/binary/function.go#L12-L20) | [解释器](artifacts/p7/p7-community-wazero-interpreter.log)与[编译器](artifacts/p7/p7-community-wazero-compiler.log)均在 struct 类型字节 0x5f 处拒绝 3 份输入 | 该版本的普通整数 Wasm 性能数据不能当作 A/B/C 的对照 |
| [Node.js 24.22.3 内置 V8 13.6.233.17](artifacts/p7/p7-v8.log) | 原 control.mjs 与新增显式 GC 组各通过 3/3 | 可观察语义独立参照。没有用 V8 结果推断 Go 的分配和栈图 |

未找到同时覆盖上述 WasmGC 输入、官方 Go 前端改造、普通 Go 栈帧和无插件加载的独立完整项目。检索范围内有多项可复用的局部实践，不能把检索无匹配解释为社区从未尝试。

## P0 · 选择 loader

两个 goloader 对照都按各自要求，在私有 SDK 副本中把 `cmd/internal` 复制到 `cmd/objfile`。下表中的原版指未改动上游仓库源码。Hotgraft 和 Sonic 的对照直接使用官方 SDK。

| 维度 | [pkujhd/goloader 597f583](https://github.com/pkujhd/goloader/tree/597f583be1faa4efd9ed8df8d12a56630838af1a) | [eh-steve/goloader 90ff3cf](https://github.com/eh-steve/goloader/tree/90ff3cfdae399da8dd0c3291ec791113d297953f) |
|---|---|---|
| 许可证、平台 | Apache-2.0。README 列出 Linux、macOS、Windows 的 x86，另有 ARM、Android 等组合 | Apache-2.0。旧版测试表列 Linux、macOS 的 amd64/arm64 与 Windows amd64。Windows arm64 有未确认项 |
| 输入和依赖 | [ReadObj / ReadObjs](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/readobj.go#L56-L78) 接收路径。UnSerialize 接收 gob 编码的 Linker。依赖 cmd/internal 副本和可读的宿主符号表 | ReadObjs 读文件，JIT 接受源码、文件或包。[execBuild](https://github.com/eh-steve/goloader/blob/90ff3cfdae399da8dd0c3291ec791113d297953f/jit/jit.go#L140-L170) 仍使用外部 Go 工具与编译产物文件 |
| 私有耦合 | [runtime 符号绑定](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/linkname.1.23.go#L113-L131)、moduledata、_func、类型表、itab、GC 位图。1.27 有专用布局 | 旧 goobj、objabi 和 runtime 类型布局。JIT 的 [gc.patch](https://github.com/eh-steve/goloader/blob/90ff3cfdae399da8dd0c3291ec791113d297953f/jit/gc.patch) 还为编译器添加类型导出能力 |
| Go 1.27.5 原版首个失败点 | [关闭 CGO 后 libdl 无可构建文件](artifacts/p0/p0-pk-build.log)。[开启后 const、base、gctest 通过](artifacts/p0/p0-baseline.log) | [根包和 JIT 构建失败](artifacts/p0/p0-eh-build.log)，symkind、dataindex、reloctype、tls 的版本条件排除新工具链 |
| 复现、适配与选择 | [隔离 CGO 依赖](repro/p0extra.sh)，明确拒绝 C 导入，3 例均[通过](artifacts/p0/p0-nocgo.log)。补内存输入、错误处理、权限切换和两项元数据修复。**采用局部适配** | 隔离的 Go 1.21.13 加补丁后，[3 种构建入口](artifacts/p0/p0-eh121.log)、[扩栈和异常测试](artifacts/p2/p2-eh121.log)通过。[jit/go.mod](https://github.com/eh-steve/goloader/blob/90ff3cfdae399da8dd0c3291ec791113d297953f/jit/go.mod#L5-L9) 实际依赖 64f9710。**参考测试和类型处理**，迁移须同时更新编译器与 loader |

| 补充候选 | 实际运行与输入 | 复用边界 |
| --- | --- | --- |
| [Hotgraft 886d4d6](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/HOTGRAFT.md#L3-L43) | 读取文件中的 Go Object，内置格式读取器。Go 1.27.5、CGO_ENABLED=0、禁用内联、保留符号并允许私有链接，[TestApply 的 17 个子用例和 TestDeferReturn](artifacts/p0/p0-hg.log)通过 | [Apache-2.0 与第三方声明](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/NOTICE)。可参考其两处元数据修复。内部 loader 基于 pkujhd，不能作为独立的底层实现重复计数。原始 agent 仍依赖外部编译和文件，旧闭包的行为也不同 |
| [Sonic loader v0.5.3](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/loader/loader_go117_test.go#L33-L138) | 接收机器码和调用方提供的函数元数据。Go 1.27.5、CGO_ENABLED=0，默认构建，[TestLoad](artifacts/p0/p0-sonic.log) 通过。覆盖 Go 回调中的 GC、返回结果和 FuncForPC | [Apache-2.0](https://github.com/bytedance/sonic/blob/02863a8a9d090946eff1370497963cbb2959c905/LICENSE)。用作注册对照。该测试只使用单一栈图索引，整段标记为不可抢占，没有覆盖 B.Eval 的多个栈图或 P4 的长循环 |

**选择依据。** P1–P7 沿用 pkujhd 的包归档读取、重定位和 runtime 注册，在[专用副本](repro/setup.sh)中叠加四份补丁。这样可以直接检验 Go 编译器的输出，保留同源静态函数做对照。尚未把 Hotgraft 或 Sonic 接到 A/B/C 做同口径比较，不能据此给三个 loader 排名。

## P1–P4 · 运行时正确性

### P1 · 函数与归档

两个预编译整数函数版本共存。直接调用与只读数据分别有 [R_CALL、R_PCREL 证据](artifacts/p1/p1-relocations.txt)。每版 4,106 个输入含整数边界，逐项与同源静态函数一致。错误魔数、截断、工具链版本、GOAMD64、缺符号和未知重定位均在发布前拒绝，旧入口可再次调用。[新映射先写后执行](artifacts/p1/p1-mappings.log)，入口范围和 FuncForPC 名称均经检查。[结果](artifacts/p1/p1.log) · [重复 20 个进程](artifacts/p1/p1-repeat.csv) · [输入与加载补丁](repro/patches/p1-loader.patch)。测试只接受固定双成员纯 Go 归档，不覆盖任意畸形输入。

### P2 · 栈增长和异常

[调用链与回溯](artifacts/p2/p2.log)穿过宿主、动态 Outer、宿主回调、动态 Inner 和 513 层递归。正常结果 65290，跨帧异常由宿主恢复为 8321，515 次 defer 顺序正确，之后可重入。常规运行记录栈局部地址移动。另用[只读容量插桩](artifacts/p2/sizeprobe.log)确认 2 KiB 增至 1 MiB，插桩组使用临时 runtime overlay，普通组使用原运行库。加载器把 PC 范围、函数表、PCDATA、FUNCDATA、类型描述和 GC 元数据挂到 moduledata。Go 依返回 PC 和活跃索引找对应栈图。类型登记与局部变量的活跃性分别检查。

两类错误都会影响 panic 恢复，已纳入升级回归。

| 触发方式 | 实际故障和修复 | 一手对照 |
|---|---|---|
| 无参循环 defer 内部 recover | [原始失败](artifacts/p2/p2-edge-before.log)中动态 deferreturn 为 0，静态为 0x98。原判断要求 FUNCDATA 数量足够才查调用重定位，漏掉合法的普通 defer。[移除此门槛](repro/patches/p2-defer.patch)后[偏移一致，返回 801](artifacts/p2/p2-edge.log) | [Go linker](https://github.com/golang/go/blob/go1.27.5/src/cmd/link/internal/ld/pcln.go#L130-L183) · [Hotgraft 修复](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/deferreturn.go#L13-L34) |
| P7 的无 defer 函数抛出空引用陷阱 | [原始失败](artifacts/p7/p7-before/slots.log)中缺失的槽被平移了 680 字节，恰好等于类型段大小。[关闭内联](artifacts/p7/p7-before/slots-noinline.log)同样触发 missing deferreturn。[仅平移有效槽，保留缺失哨兵](repro/patches/p7-sentinel.patch)，修复后[两种模式均通过](artifacts/p7/p7-check.log) | [Go runtime 的缺失值定义](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L1265-L1281) · [Hotgraft 同例](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/internal/goloader/link/ld.go#L211-L220) |

### P3 · 唯一强引用与写屏障

[工厂在堆上分配](artifacts/p3/p3-factory.txt) 2,056 字节对象。宿主只持有 weak.Pointer，动态帧经无参回调扩栈、挂起，另一 goroutine 施压并强制 4 轮 GC 后才首次观察弱引用。[编译器输出](artifacts/p3/p3-roots.asm)显示 Hold 中调用回调的指令从偏移 47 开始。CallersFrames 返回的 PC 偏移为 48，落在该指令内。动态查询得到栈图索引 2，单个活跃位为 01。恢复后检查原对象身份及内容，返回后首轮 GC 弱引用失效。Drop 在挂起期间已经失效。三种配置合计动态 Hold、Drop 各 48 次，静态同量。标记期 Store 每组 8 次，动态合计 24 次，目标符号、可达性与释放均通过。写入前源对象可能仍被栈根保护，未证明目标已扫描，不能单凭存活断言屏障是唯一原因。[默认](artifacts/p3/p3.log) · [加强 GC 检查](artifacts/p3/p3-checkmark.log) · [关闭缩栈和异步抢占](artifacts/p3/p3-noshrink-noasync.log)。社区近例有 [launix-de/go 嵌套动态帧](https://github.com/launix-de/go/blob/50e35b5c51e45c6be6fcdbcf5f195677d0fcc71a/src/runtime/jit/stackmap_amd64_test.go#L46-L132)和 [NyanJIT 标记期写入](https://github.com/nyanjit/nyanjit/blob/739323f9efb90ad60d2f16b506ce8041781c1463/store_pointer_linux_test.go#L290-L373)。前者使用修改版 Go，二者只作源码参照。

### P4 · 调度与抢占

[38 字节循环](artifacts/p4/p4-loop.asm)无调用、主动让出或宿主回调。独立仿射幂运算校验结果。单 P 默认的 6.5 亿轮辅助组中，动态和静态各 5/5 次在 GC 返回后仍采到循环栈。动态区内 294 个异步抢占事件中有 205 个发生在 GC 返回后。较短的 1.8 亿轮主测，每组 7 次，单 P 动态定时器延迟中位数 6.64 ms，关闭异步抢占后 360.56 ms。GC 在结束时间戳之前返回的动态 2/7、静态 1/7。四 P 默认动态均在循环结束前完成。四 P 关闭异步抢占后，动态组每轮 GC 暂停累计时长中位数约 331 ms。单 P 边界处可能在函数刚返回后切走，判断是否在函数内以 trace 和栈样本为准。[中位数、p95 与各组事件](artifacts/p4/p4-summary.txt) · [NyanJIT 单 P 对照](https://github.com/nyanjit/nyanjit/blob/739323f9efb90ad60d2f16b506ce8041781c1463/examples/preemption/main.go#L1-L30)。结论限于该无指针循环。

## P5 · 把编译器放进宿主

在隔离工具链中复用[原仓库适配器](https://github.com/xowenx/wasm-go-jit/blob/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d/experiments/compiler/compiler_plugin.go.txt)，构建阶段接入 cmd/compile，并在 cmd 树内使用 cmd/internal。把固定 stub 与 Wasm 输入送入 noder，归档写入可 Seek 的内存缓冲，补写 archive header 后直接交给 loader。编译器使用独立 FlagSet，串行锁和显式状态清理。检查宿主参数、Usage、flags、包符号、目标包、编译上下文和输出缓冲。未证明所有私有缓存均无泄漏。

- 同一进程依次生成两种对象生命周期 × 128 个单字节有符号常量。独立编译器使用相同包路径、guest.go 路径、参数和依赖。两侧使用纯 Go 归档参数，移除了插件专用 dynlink 选项。这三份样例无外部 Go 源码导入。
- [普通轮次](artifacts/p5/p5-sweep.log)与[跟踪轮次](artifacts/p5/p5-traced.log)各 256 份都经 bytes.Equal 比较并加载，另由脚本独立核对[参考归档](artifacts/p5/p5-oracle.log)的摘要、大小及顺序。对照输出由外部监督器提前生成，仅送到比较分支，实际加载的字节来自宿主本次编译。每轮分别穿插错误头、截断、常量编码、尾随字节、非法局部索引、操作数栈下溢各 4 次，错误后的正确输入仍逐字节一致。[错误注入](repro/compiler/host.go.txt)只覆盖布局 A、关闭内联的组合。256 个有效变体未逐个调用 guest。两条编译路径共享 Wasm 前端，执行语义另用 P7 的 A/B/C 对照。
- [构建信息](artifacts/p5/p5-binary.log)、[进程核验](artifacts/p5/p5-verify.log)和[访问清单](artifacts/p5/file-access.txt)显示宿主内含 gc.Main、ssa.Compile 和 loader。样例运行期不依赖 Go SDK、依赖归档、插件和编译链接子进程。需要读取自身未剥离符号的 ELF，测试观察还使用 Linux procfs。关闭工具计数文件，内存模式不清理同名磁盘文件。只恢复显式识别的输入错误，其他内部错误仍可能经 [ErrorExit](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/base/print.go#L275-L281) 退出进程。
- [go-backend-ssa 4c5d86e](https://github.com/zhouguangyuan0718/go-backend-ssa/blob/4c5d86e405c6554b07b6a1b07457d6f3250fc1bd/compiler/compiler.go#L636-L710) 已将 Go 1.27.1 后端库化，返回内存归档，采用独立上下文和[分类错误处理](https://github.com/zhouguangyuan0718/go-backend-ssa/blob/4c5d86e405c6554b07b6a1b07457d6f3250fc1bd/compiler/compiler.go#L282-L311)。用本机 Go 1.27.5 构建并执行其[多次调用、依赖、失败恢复、诊断定位测试](artifacts/p5/p5-backend.log)均通过。未把该库的 1.27.1 归档混入本实验。建议复用隔离方法并先确认许可与版本同步成本。[官方编译器库化提案](https://github.com/golang/go/issues/15108)核查时仍开放。

## P6 · 发布和回收

[单写者串行编译注册](repro/compiler/host6.go.txt)，用 atomic.Pointer 发布新的不可变入口描述。调用方获取一次入口，旧闭包继续持有旧实例。每轮 128 份注册，127 份激活。前端出错时不动旧入口，另一份在完成注册后被测试策略拒绝，仍占一个槽位。单轮到限后连续 1,024 次拒绝未缓存版本，当前入口仍工作。旧 B 跨越全部更新后返回 42，新 C 返回 43，逃逸的 B 函数再次调用 77 得到 102。并发测试使用一个更新者和一个读取当前实例的执行者，旧实例另有挂起调用，未覆盖多个写者对同一实例并行调用。

[4 轮压力测试汇总](artifacts/p6/p6-summary.log)覆盖 4 P 两次、1 P、加强 GC 检查。合计 60,798,600 次读路径调用、432 次并发显式 GC 和 360 次全栈回溯。四份 pprof 均含动态 Eval。单 P 读者观察到 26 次不同版本，其余版本在最后直接复验。性能样本与这组压力测试独立。

| 代表轮次 | 代码映射 | 数据映射 | 数据内 pclntab | GC 后 HeapAlloc | RSS |
|---|---:|---:|---:|---:|---:|
| 编译器预热，无版本 | 0 | 0 | 0 | 7.84 MiB | 40.19 MiB |
| 32 份注册 | 128 KiB | 128 KiB | 57,472 B | 11.40 MiB | 41.79 MiB |
| 64 份注册 | 256 KiB | 256 KiB | 114,976 B | 11.50 MiB | 42.83 MiB |
| 128 份注册 | 512 KiB | 512 KiB | 229,976 B | 12.30 MiB | 43.64 MiB |
| 停止压力、清理空闲堆页后 | 512 KiB | 512 KiB | 229,976 B | 10.21 MiB | 38.03 MiB |

[代表轮次日志](artifacts/p6/p6-main.log)中类型数据 87,040 B 和 pclntab 都在数据映射内，不能重复相加。另有函数表容量 16 KiB、typemap 1,024 项和宿主保留对象。采样器、编译器及分配器均影响 HeapAlloc 和 RSS，不能把差值全归给模块。128 份和 1 MiB 是试验预设的版本数与映射预算，只适用于所测固定布局。一次新注册平均消耗两页，首次达到限额就拒绝。总进程内存没有由此获得硬上限。

**卸载仍是阻断项。** 在途计数归零后仍可持有函数值、返回地址、类型、itab 或旧的 runtime 查询结果。实测保存的非内联 `*runtime.Func` 指向旧数据映射。[FuncForPC 与 Name](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L782-L818) 和 [funcInfo](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L342-L370) 说明后续查询仍读此区域。GC 使用[模块快照](https://github.com/golang/go/blob/go1.27.5/src/runtime/mgcmark.go#L224-L237)，类型去重还会[保留 typemap](https://github.com/golang/go/blob/go1.27.5/src/runtime/type.go#L437-L485)。本实验没有调用[上游 Unload](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/ld.go#L675-L683)。Go 的 [plugin 关闭提案](https://github.com/golang/go/issues/20461)仍开放。

采用保守策略，在 runtime 能看见模块前保留强引用，并对已进入注册阶段的失败持续计费。最终集成版本还防止异常路径清理已经可见的映射。此举不能把 runtime 内部异常转换成安全的事务回滚。[上游链表写入](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/module.go#L66-L78)与 [runtime 读者](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L864-L875)缺乏可依赖的公开同步契约。禁止把压力测试成功等同于无竞态证明。另见 [Hotgraft 的 48 MiB 代码池及满额重启](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/docs/internals/memory-and-safety.md#L3-L23)，其[旧闭包行为](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/agent/agent_test.go#L466-L518)与本试验的固定旧版本语义不同。

## P7 · 语义与性能

复用[原宿主断言](https://github.com/xowenx/wasm-go-jit/blob/21bfffec6167ea6157f6a74530c4ebbb4cf970af81d6a95ba468a2b99a44768d/experiments/compiler/host/main.go#L135-L214)，同时运行未改动的原宿主，以及统一计时的插件和内存两个宿主。样例只替换指定布局的 3 个合成函数体，允许名单校验完整字节摘要。原插件使用 dynlink 模式编译，候选生成纯 Go 归档，二者内联与优化开关保持相同。此处比较完整可用路径，不能把差异全部归于重定位算法。独立的[文件和进程检查](artifacts/p7/file-access.txt)覆盖首轮与修正清理后的两种内联配置。候选宿主读取自身 ELF，未观察到外部编译或链接进程。

| 输入 | eval(17) | 第一次求值后强制 GC 再 read | 默认内联 / 关闭内联的 Go 堆分配 |
|---|---:|---|---:|
| A | 42 | 空引用陷阱 | 0 / 0 |
| B | 42 | 17 | 1 / 1 |
| C | 43 | 17 | 1 / 1 |

所有初始 read 都触发空引用陷阱，负数、i32 回绕和不同实例的全局引用检查通过。暂停 B 时强制 GC，发布 C 并再次 GC，旧 B 返回 42、保留 17，新 C 返回 43、之后保留 88。切回 A 命中原代码缓存。分配用 testing.AllocsPerRun 每个样例 10,000 次正常调用，排除实例工厂、异常和编译。[默认内联](artifacts/p7/p7-mem-normal.log) · [关闭内联](artifacts/p7/p7-mem-noinline.log) · [插件路径](artifacts/p7/p7-plugin-normal.log) · [V8](artifacts/p7/p7-v8.log)。

### 主测结果

Linux/amd64，Go 1.27.5，GOAMD64=v1，Xeon Platinum 8573C，CPU 配额 4，进程亲和性 0–3，GOMAXPROCS=4，GOGC=100，GCC 14.2.0。语义、跟踪、预跑和计时分开。预设 60 对新进程，6 种顺序各 10 对，交替先运行哪条路径。每对使用相同输入顺序。首个模块测冷启动，第二、三个模块测已初始化进程收到未缓存输入至入口发布。文件页缓存按预跑后的自然状态共享，未清空系统缓存。每个进程超时 20 秒，120 个进程全部成功。下表单位为毫秒，格式为 **中位数 / p95**。中位数取中间两数的均值，p95 取升序第 ceil(0.95 n) 项。表中数值从原始 ns 直接舍入，避免由四位小数摘要二次舍入。

| 路径与输入 | 编译 n=40 | 链接 n=40 | 注册、实例化与发布 n=40 | 就绪 n=40 | 冷启动至首次正确结果 n=20 |
|---|---:|---:|---:|---:|---:|
| 内存 A | 4.41 / 6.29 | 0.42 / 1.39 | 0.36 / 1.76 | **5.39 / 8.42** | 74.57 / 102.50 |
| 内存 B | 4.96 / 7.42 | 0.43 / 1.73 | 0.37 / 2.10 | **6.04 / 10.10** | 71.85 / 93.38 |
| 内存 C | 4.61 / 7.43 | 0.49 / 1.21 | 0.39 / 1.76 | **5.65 / 9.47** | 71.53 / 97.86 |
| 插件 A | 8.46 / 12.39 | 225.39 / 324.08 | 3.72 / 8.24 | 239.05 / 337.35 | 261.23 / 332.68 |
| 插件 B | 9.09 / 12.37 | 222.36 / 295.17 | 4.02 / 8.90 | 235.42 / 311.34 | 260.08 / 376.61 |
| 插件 C | 9.49 / 18.05 | 223.65 / 289.42 | 3.66 / 6.77 | 236.92 / 315.96 | 252.01 / 277.35 |

- [共享计时框架](repro/comparison/engine.txt)在准备好输入字节后开始计时，含摘要校验和首次编译。内存链接以归档就绪为起点，以[重定位结束](repro/patches/p1-loader.patch)为终点，之后做权限切换、元数据注册、查找和入口发布。链接结束时还不能调用新函数。插件链接包括外部链接命令及其 I/O，plugin.Open 和 Lookup 在下一阶段。就绪直接计时，360 条记录均与同样本三阶段之和相等。冷启动另由父进程从启动宿主计至收到首个正确值，包含初始化和管道开销。
- 预热后，三组内存链接中位数均低于 1 ms，就绪中位数均低于 10 ms。单次达到链接目标的 A/B/C 分别为 36/40、36/40、35/40，达到就绪目标为 38/40、37/40、38/40。三个链接 p95 均超 1 ms，B 就绪 p95 略超 10 ms。主测最慢的预热后未命中 A 用了 31.84 ms，编译占 28.86 ms。不能据此承诺固定时延。
- 同轮对比，预热后未命中就绪 120/120 次更快，冷启动 60/60 次更快。逐对插件耗时除以内存耗时的中位数，A/B/C 分别为 43.12、40.66、41.43。按预热后未命中累计时间，插件组外部链接占 94.4%，内存组编译占 80.6%。冷启动的主要成本为候选宿主首次建立符号表，初始化中位数 58.58 ms，插件初始化为 12.62 ms。
- 内存路径的预热后未命中首次求值中位数分别为 465.5、536.5、561 ns，重复调用批均值的中位数为 4.05、11.74、11.92 ns。插件对应首次 822、1,062、1,101 ns，重复 4.79、19.38、16.75 ns。每批 10,000 次，通过已发布入口调用，包含计时开销和可能发生的 GC。相同模块缓存命中含摘要查找、创建新实例及发布，每模块每条路径 6,060 次，内存路径中位数分别 286、289、289 ns，插件为 349、352、348 ns。命中样本在进程内相关，不能视为数千次独立冷启动。

[首轮计划](artifacts/p7/primary/plan.json) · [360 条记录 CSV](artifacts/p7/primary/samples.csv) · [完整统计与 p95](artifacts/p7/primary/summary.txt) · [逐进程日志](artifacts/p7/primary/hosts.log) · [失败清单](artifacts/p7/primary/failures.json)。独立复算确认了样本数、顺序、分段和、主要分位数及逐对结果。

### 构建和驻留代价

| 口径 | 内存候选 | 插件对照 |
|---|---:|---:|
| 各自空 Go build cache 下的单次构建 | 首轮集成宿主 60.40 秒 | 原宿主 10.16 秒，接着构建编译器插件 65.06 秒 |
| 启动所需主要宿主产物 | 37.28 MiB | 原宿主 5.60 MiB + 编译器插件 44.76 MiB |
| 三个 guest 的映射字节中位数 | 24 KiB，含 pclntab 约 5.3 KiB | 文件支持的三个 guest .so 映射约 4.68 MiB |
| 进程 VmHWM 中位数 / p95 | 37.84 / 40.85 MiB | 40.52 / 41.19 MiB |
| 清空活跃入口、释放空闲堆页后 RSS 中位数 | 32.76 MiB | 37.50 MiB |
| 同时点 HeapAlloc 中位数 | 9.56 MiB | 4.45 MiB |

上述构建成本与运行时加载时长分开。空缓存重建的[首轮宿主与被测二进制逐字节一致](artifacts/p7/p7-cleanbuild.log)。[插件构建日志](artifacts/p7/p7-ctrlbuild.log)另列依赖配置、Go linker 和预构建独立编译器。独立编译器在已有部分构建缓存时另耗 42.56 秒、约 34.15 MiB，一次构建后可给全部参考样本复用。计时版插件宿主另在已有缓存基础上构建，见[初次构建](artifacts/p7/p7-build.log)和[修复槽位后的增量构建](artifacts/p7/p7-fixedbuild.log)。插件部署还依赖链接工具及其输入，不包含在上表两份主要产物之中。进程 VmHWM 不含外部工具子进程。两侧均保留代码缓存，插件映射只统计带 guest 文件名的部分，匿名数据及堆开销不能相抵。

### 两次复跑与集成负例

每次复跑都重新运行 60 对进程，沿用相同的分组、顺序和计时边界，数据分组保留。表中各格按 A / B / C 顺序，单位为 ms。三轮的 180 对进程共 360 次启动均成功。正常路径的成功率不包含刻意构造的负例。

| 批次 | 内存链接中位数 | 内存就绪中位数 | 内存就绪 p95 | 插件就绪中位数 |
|---|---|---|---|---|
| [首轮](artifacts/p7/primary/summary.txt) | 0.42 / 0.43 / 0.49 | 5.39 / 6.04 / 5.65 | 8.42 / 10.10 / 9.47 | 239.05 / 235.42 / 236.92 |
| [独立源码目录复跑](artifacts/p7/repeat/summary.txt) | 0.38 / 0.45 / 0.43 | 5.22 / 6.14 / 5.70 | 10.10 / 12.28 / 10.19 | 246.63 / 246.66 / 255.44 |
| [修正错误清理后](artifacts/p7/guard/summary.txt) | 0.38 / 0.42 / 0.42 | 5.41 / 5.46 / 5.08 | 10.52 / 9.50 / 8.76 | 238.36 / 229.44 / 228.52 |

全链路负例暴露了实验适配中的另一处错误。为保留已向 runtime 发布的模块，适配代码在 P7 的失败清理中读取了具名返回值。链接失败返回 nil 时，defer 执行之前该值已被清空，[缺失符号原本应返回错误，却触发了 panic](artifacts/p7/p7-before/error-cleanup.log)。[修复版](repro/compiler/prepare.py)在注册前保存本次分配的独立引用，清理时检查该引用。此问题来自本次实验改动，不能归因于原项目。新增[集成负例](repro/comparison/rollback.py)后，连续 16 次显式错误，每次强制 GC 后旧入口都能执行。这条诊断路径直接调用 Load，未走配额扣减，不能证明配额回滚。[错误回归、P6 与双内联配置结果](artifacts/p7/guard/direct.log)。[最终修订版的空缓存重建](artifacts/p7/guard/p7-cleanbuild.log)耗时 59.74 秒，产物 39,088,193 B，与最终计时版本逐字节相同。中间一轮的独立源码目录复跑复用了 Go 构建缓存，不参与冷构建成本比较。最终一轮内存链接 p95 为 1.06 / 0.89 / 1.60 ms，冷启动中位数为 70.71 / 68.38 / 72.38 ms。

[第二轮构建](artifacts/p7/repeat/p7-build.log)使用不同的源码目录和已有缓存。其 A/B/C 归档相对首轮各多 32 B，插件的三个 guest 文件映射合计多 12,288 B。首轮与[第三轮](artifacts/p7/guard/p7-build.log)的宿主摘要也不同。完整记录按[首轮](artifacts/p7/primary/)、[独立目录复跑](artifacts/p7/repeat/)和[修正清理后](artifacts/p7/guard/)存放。

结论在三轮间保持一致。预热后每个输入的两个中位数目标均达到，但就绪 p95 跨轮次波动，不能保证低于 10 ms。一次清理改动带来的时延变化无法从跨轮次数据中单独识别。

### 发布脚本验证

从干净导出目录运行[当前脚本](run.sh)，独立验证一次完整流程。脚本校验同一批编译器输入，把失败清理保护提前到 P5/P6 共用的构建步骤。这轮与上面三轮探索记录分开统计。

[新增 60 对进程](artifacts/p7/validation/summary.txt)全部成功。预热后首次加载 A/B/C 的就绪时间如下，单位为 ms。每个单元格为 40 次观测的中位数 / p95。

| 路径 | A | B | C |
| --- | ---: | ---: | ---: |
| 内存 | 5.88 / 11.89 | 5.78 / 8.04 | 5.73 / 9.58 |
| 插件 | 241.84 / 315.68 | 240.95 / 318.14 | 239.57 / 305.78 |

可选的[空缓存重建](artifacts/p7/validation/p7-cleanbuild.log)生成 39,084,057 B 的宿主，和本轮实际执行的二进制逐字节一致。重建时还在编译社区对照，耗时不参与前三轮的构建成本比较。六份社区引擎输出与已存记录逐字节一致。

[逐进程记录](artifacts/p7/validation/hosts.log) · [每次加载](artifacts/p7/validation/samples.csv) · [候选构建](artifacts/p7/validation/p7-build.log) · [对照构建](artifacts/p7/validation/p7-ctrlbuild.log)

## 决策与下一步

1. **只需要 WasmGC 语义**时，先用 go-quickjs 的解释器和 JIT 跑真实模块，核对支持范围、回退计数、资源限制和性能。wazero PR 的解释器可作交叉参照。此次没有把两者纳入速度排名。
2. **需要 Go 编译器优化和原生 Go 栈帧**时，试点限于固定 Linux/amd64、Go 1.27.5、可信模块、单写者、无自定义初始化与新增 itab 的场景。对外先固定输入、陷阱、实例生命周期和资源耗尽错误。到限拒绝新版本，已有版本继续服务。若业务要求无重启持续更新且旧函数能逃逸，停止扩大这一路线，先解决生命周期契约。
3. **进入长期宿主前**，必须单独核定总体内存、配置上限、版本到达率、允许重启窗口和状态迁移。若已占 s 个槽，每单位时间固定注册 r 个新版本（r 大于 0），按每个样例两页计算，约 (128−s)/r 个时间单位后到限。注册后被拒绝也占槽，缓存命中不增加唯一版本。非固定模块须先按实际映射和元数据测算。
4. **Go 升级门槛**包括 goobj 归档和重定位、ABIInternal、私有编译器状态、_func、moduledata、栈图偏移、写屏障、类型去重和模块发布协议。每次工具链更新都应重跑两类 defer 回归、唯一根和抢占实验、256 份字节对照、并发版本压力与 A/B/C。失败时保持原入口，停止接收不匹配归档。尚未验证通用 Wasm 校验、沙箱、跨平台、真实业务模块和安全卸载。

[最终修复后 P1–P6 回归记录](artifacts/p7/regression.log) · [复跑说明](repro/README.md)。本报告的结论只覆盖列出的版本与测试条件。
