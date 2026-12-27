# 原生 Go 动态加载的可行边界 · P8–P14

[评审原件](../REVIEW.md) · [P0–P7](../REPORT.md) · [复跑与数据说明](REPRODUCE.md) · [首轮记录](artifacts/) · [独立目录复跑](artifacts/repeat/) · [空目录全流程](artifacts/validation/)

**建议保留固定环境下的 Go 原生栈试点。真实 MoonBit 模块的下一道门槛是前端支持。** 本次已在同一个动态 Go 帧中观察到活引用、无轮询抢占和 GC 完成，也在不带 SDK 的环境中运行了从独立 Go module 构建的宿主。现有前端仍只识别受控样例。对同源的额度模块，线性内存目标通过了 8 种外部配置，WasmGC 目标通过 5 种，现有 GoEngine 在执行前就拒绝了 WasmGC 输入。

| 问题 | 实验判定 | 对下一步的影响 |
| --- | --- | --- |
| [P8](#p8) 动态循环能否跨 GC 保活对象 | 默认动态 Hold 首轮和复跑各命中 5/5 | 保留原生 Go 帧路线，仍需验证真实函数的栈图 |
| [P9](#p9) 链接失败能否保持账目一致 | 原路径快照 panic 可复现，修复通过四种异常对照 | 在单写者下显式结算，未知状态停止接纳 |
| [P10](#p10) 普通应用能否接入 | 独立 main 可运行，构建依赖专用 overlay 和符号表 | 固定构建环境，暂不承诺通用 SDK |
| [P11](#p11) 预建索引是否值得 | 每次重读宿主做完整校验的方案更慢 | 只有部署已能保证宿主身份时再考虑轻量校验 |
| [P12](#p12) 复用和直接交接有多少收益 | 复用使每次分配的字节数下降约 41%，直接交接主要降低输出成本 | 优先复用 SSA 缓存，保留归档作为对照 |
| [P13](#p13) 是否能逐函数注册并长期驻留 | 链尾查找随注册数变慢，批处理仍可能超预算 | 按整版预检容量，限制注册数，预留换进程的路径 |
| [P14](#p14) 社区能否运行真实模块 | 相同源码的编译目标改变兼容矩阵 | 用现成引擎维护语义基准，按[整批实测](#新模块的整批耗时)决定何时编译 |

实验日期为 2026-12-26 UTC，基于 [471260a](https://github.com/xowenx/wasm-go-jit/commit/471260a8e347abb507fc93f2241e969d7c814250c93cf6d6d35ecca232dab9df)。Linux/amd64、Go 1.27.5、GOAMD64=v1，候选宿主关闭 CGO。假设输入可信、单写者、保留已注册模块。这里的代码与宿主同权限。各项以独立实验或 overlay 验证，P11 基于 P10，P12 使用 P10 的参考归档。P9 的结算修复、P12 的交接改动和 P13 的边界修复没有合成一个可部署引擎。原 [REVIEW.md](../REVIEW.md) 中的状态对应实验前的时间点。

[直接查看空目录验收](#空目录验收) · [取舍与继续条件](#取舍与继续条件)

### 先核对基线

[独立复算](audit.py)覆盖 P7 四批共 1,440 条记录。按进程对与输入匹配，内存路径在预热后未命中的 480/480 对、首次结果的 240/240 对中更快。只看原发布验证批，120 对就绪耗时比的中位数为 41.51×，113 次内存就绪低于 10 ms。60 对冷启动的中位数为 73.00 和 258.29 ms，逐对比值中位数为 3.58×。[复算输出](artifacts/baseline.txt)还显示，预热后编译占内存路径累计就绪时间 82.78%，外部链接占插件路径 94.21%。这两个比例解释了为什么需要拆分 P11 和 P12。倍率只适用于 P7 的 A/B/C 和原计时边界，不能用来估算业务执行吞吐。

[从空目录建立的新基线](artifacts/p7/fresh/)另有 60 对进程。内存路径在预热后 120/120 对、首次结果 60/60 对中更快，逐对比值中位数分别为 43.19× 和 3.81×。预热后的就绪耗时 110/120 次低于 10 ms。这批保留独立的运行顺序、日志、CSV 和摘要，不并入原四批。

<a id="p8"></a>
## P8 · 在同一动态帧中验证活引用和抢占

**首轮与复跑的动态 Hold 均有 5/5 个有效窗口。** 恢复后的对象身份、257 个字、计算结果全部正确。两轮的动态 Drop 和 Early 在有效窗口内均未观察到对象仍存活。首轮所有试验均在退帧后第 1 次显式 GC 检查到弱引用失效，判据上限设为 8 轮。

[工厂与观察者](p8/main.go.txt)在单 P 上关闭自动 GC。工厂分配 2,056 字节的堆对象，向观察者只交付 `weak.Pointer`。另一 goroutine 在显式 GC 前后采集全栈，GC 返回后才读取弱引用。[被测函数](p8/live.go.txt)完成 6.5 亿轮整数递推，另一种按幂合成仿射变换的算法给出预期值。Hold 循环后才使用指针，Drop 在循环前完成读取，Early 让持有指针的辅助帧先返回。

[编译器输出与静态反汇编对照](artifacts/p8/loops.txt)显示，Hold 在偏移 39 调工厂，返回指针在 AX。循环覆盖 `[53,88)`，7 条指令没有调用或轮询，也不改写 AX。直到偏移 88 才把 AX 写入栈槽。动态入口由 `runtime.FuncForPC` 确认，静态对照与动态归档使用同源函数。

| 首轮模式 | 动态 Hold 有效窗口 | 其中观察到存活 | 说明 |
| --- | ---: | ---: | --- |
| 默认 | 5/5 | 5 | 静态 Hold 同为 5/5 |
| `clobberfree=1` | 2/2 | 2 | 释放内存填充对照 |
| `asyncpreemptoff=1` | 0/2 | — | 缺少目标窗口 |
| `gccheckmark=1,clobberfree=1` | 0/2 | — | [该版本会关闭异步抢占](https://github.com/golang/go/blob/go1.27.5/src/runtime/runtime1.go#L431-L445) |

[逐次窗口](artifacts/p8/windows.csv)将 GC 请求前、请求至返回、返回至函数退出分开。仅当两侧全栈均命中、GC 已在函数退出前完成且请求前及返回后都有循环内异步抢占，才计有效窗口。首轮默认动态 Hold 三段分别为 5、87、183 次，其中 87 次里只有 5 次落在 concurrent mark 区间。[复跑](artifacts/repeat/p8/summary.txt)分别为 5、84、172 次，落在 mark 内的仍为 5 次。[解析器](p8/summarize.py)按目标 G 的一次 Running→Runnable 记一次，检查 `runtime.asyncPreempt` 和目标帧。该版 amd64 [trace 栈](https://github.com/golang/go/blob/go1.27.5/src/runtime/tracestack.go#L216-L241)按[返回地址减一](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L119-L132)解析，恢复偏移加一后还要匹配指令边界。

**能推出的范围。** Go 的[异步抢占入口](https://github.com/golang/go/blob/go1.27.5/src/runtime/preempt_amd64.s#L8-L31)保存寄存器，[GC 会保守扫描相关帧](https://github.com/golang/go/blob/go1.27.5/src/runtime/mgcmark.go#L1079-L1143)。因此本例支持活引用在抢占中存活。过期值仍可能延迟回收，不能从此例推出任意 PC 上都存在精确栈图。

**社区对照。** [Go 自测](https://github.com/golang/go/blob/go1.27.5/src/runtime/testdata/testprog/preempt.go#L17-L70)已有单 P 无同步安全点的试验。[Go #78189](https://github.com/golang/go/issues/78189)核查时仍开放，截至 2026-12-26 UTC，[CL 826384 PS12](https://go-review.googlesource.com/c/go/+/826384/12/src/runtime/jit/emit_amd64_test.go#198)仍处于 NEW 状态，循环主动选择回边检查，[指针槽测试](https://go-review.googlesource.com/c/go/+/826384/12/src/runtime/jit/stackmap_amd64_test.go#46)经过回调。[QBE v0.7.0 的运行约束](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/RUNTIME_CONTRACT.md#L178-208)指出 `FuncFlagAsm` 会阻止异步抢占，裸循环可长期阻塞 GC。这是不同帧注册策略的直接反例。

<a id="p9"></a>
## P9 · 链接失败后的账目与旧入口

**评审的空槽推断已动态复现。** [旧实现](../repro/compiler/host6.go.txt#L29-L38)明确选择预留后持续计费。缺陷在于 [snap](../repro/compiler/host6.go.txt#L162-L185) 假定所有付费槽都有模块。安装 B 后，[探针](p9/probe.go.txt)直接以 `p.charge` 调用 `LoadReserved`，真实缺失符号为 `dyn/missing.Absent`。

| 阶段 | [原路径](artifacts/p9/original.log) 槽数 / 有模块 / 字节 | [结算修复](artifacts/p9/direct.log) 槽数 / 有模块 / 字节 |
| --- | --- | --- |
| 安装 B | 1 / 1 / 8,192 | 1 / 1 / 8,192 |
| 缺符号 | 2 / 1 / 16,384，快照 panic | 1 / 1 / 8,192，快照成功 |
| 再装 C | 3 / 2 / 24,576，快照仍 panic | 2 / 2 / 16,384，快照成功 |

两条路径上，对输入 17，旧 B 都返回 42，新 C 都返回 43。旧版的失败发生在统计路径。P7 先前的失败回归直接调用 Load，未覆盖这个带配额的入口。

[修复 overlay](p9/repair.py)在 loader 的串行锁释放前执行[结算回调](p9/meter.go.txt)。仅在未加入永久保留列表且映射清理得到确认时退还预留。已进入保留列表的模块保留强引用和费用。无凭据或状态矛盾时保守扣费、停止接纳新版本，快照分别统计有模块的槽和待核实槽。`LabCount` 读的是调用 `addModule` **前**追加的 `labPermanent`，依赖单个发布者独占该列表。下表的“注册”由调用路径和保留列表共同判定，没有单独遍历 runtime 的链表。

| 试验 | 观测 |
| --- | --- |
| [16 次缺符号](artifacts/p9/repair.log) | 每次快照、GC、旧 B 均成功，下一次 C 正常。按[系统调用](artifacts/p9/maps.log.gz)逐页复算，288 个 4 KiB 映射中释放 32 个，最终 128 页 RX 和 128 页 RW |
| 策略拒绝已注册的 A | 保留第三个槽与 24,576 字节总费用，入口仍为 C，可继续接纳。到 128 槽、1 MiB 时已有 127 次发布，再拒绝 1,024 次，旧闭包仍返回 102 |
| [丢失清理凭据](artifacts/p9/receipt.log)、[注册后中断](artifacts/p9/registered.log)、[注册后丢失凭据](artifacts/p9/lostpin.log)、[清理不完整](artifacts/p9/short.log) | 每例在独立进程中保留两槽费用，停止新增，B 仍返回 42。最后一例缩短传入 Munmap 的切片，得到 EINVAL，确认代码页消失、数据页仍映射 |

[并发读与 GC 回归](artifacts/p9/concurrent.log)覆盖已发布后切换和旧函数值。单写者串行化依然不能证明与 [runtime 无锁查询](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L864-L871)之间的同步协议，也不支持卸载。

**社区对照。** [上游 goloader](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/ld.go#L532-L546)在登记模块后还要初始化类型等元数据。[QBE](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/internal/loader/mem.go#L93-154)区分初始化失败清理与已注册代码禁止关闭。[Hotgraft](https://github.com/hamdiwanis/hotgraft/blob/886d4d69ef60d8c220b189aab8f1fc27a137ba8c/agent/agent.go#L111-L123)明确永久保留旧代码，池满后请求重启。三者都没有为本项目的预留账目提供现成保证。

<a id="p10"></a>
## P10 · 从普通 Go 应用调用

**构建机需要工具链，运行机可只带未剥离符号的宿主。** [独立 main](p10/app.go.txt) 属于 `example.org/normalapp`，通过 [jitlab.New 和 Instantiate](p10/api.go.txt) 获取函数值。该入口只接受三个指定摘要。256 变体和完整 A/B/C 回归走同一二进制的诊断入口，不能据此扩大对外输入范围。

| 环节 | 已验证的条件 |
| --- | --- |
| 构建 | 用磁盘未修改的 Go 1.27.5 执行 `go build -pgo=off -overlay …`，从实验 SDK 生成[覆盖清单](artifacts/p10/overlay.txt)。替换 10 个 SDK 文件，虚拟添加 140 个 loader 文件和 5 个入口文件。[依赖](artifacts/p10/deps.txt)包含 64 个 `cmd/compile/internal` 或 `cmd/internal` 包、11 个 loader 包。无 overlay 时找不到 `cmd/compile/jitlab` |
| 产物 | [首轮](artifacts/p10/summary.txt)正常宿主 39,068,654 B，CGO 关闭，无动态依赖。`-s -w` 后 27,943,072 B，[初始化查不到 runtime.lock](artifacts/p10/stripped.log) 并 panic，API 未返回可恢复错误 |
| 隔离运行 | [驱动](p10/verify.py)用 bubblewrap 建 PID 与挂载隔离，挂入只读 `/app`、procfs 和同路径空目录，清空环境后只设置运行参数，PATH 无有效程序。普通 A/B/C 和跟踪 sweep 的 `execve("/app")` 之后只建线程，未创建编译、链接或其他进程 |
| 归档与状态 | [常规](artifacts/p10/sweep.log)与[跟踪](artifacts/p10/trace.log)各 256 份逐字节相同并加载，各有 6 类输入错误共 24 次。A/B/C [正常](artifacts/p10/normal.log)和[关闭内联](artifacts/p10/noinline.log)均通过，正常求值分配为 0/1/1，暂停的旧 B 与新 C 分别返回 42 和 43，状态分离 |
| 反向验证 | [参考编译器](p10/oracle.py)在宿主启动前生成[参考流](artifacts/p10/reference.tsv)，按与 P5 相同的顺序由 stdin 交给 sweep 比对。只改动第一份参考归档的最后一字节，[首轮宿主报告首个差异在 22,715](artifacts/p10/mismatch.log)，未加载该归档 |

[普通 trace](artifacts/p10/normal.trace.gz) 和 [sweep trace](artifacts/p10/trace.trace.gz) 保留应用启动后完整的 `%file,%process` 跟踪。首轮另有 6 和 560 次工作目录 `newfstatat`，不能声称完全没有文件系统调用。成功打开的文件包括自身 ELF 和 procfs。本实验没有通过文件传递编译产物。构建期仍需取材于 go-lab。升级至少需要重新生成覆盖、复核私有包及 ABI、符号与注册布局，并重跑语义及失败对照。没有跨 Go 版本工时数据。

**社区对照。** [go-backend-ssa 的独立消费者](https://github.com/zhouguangyuan0718/go-backend-ssa/blob/4c5d86e405c6554b07b6a1b07457d6f3250fc1bd/testdata/consumer/consumer_test.go#L417-L466) 能读出机器码和 PCSP，并写内存归档。该提交针对 Go 1.27.1，[执行测试](https://github.com/zhouguangyuan0718/go-backend-ssa/blob/4c5d86e405c6554b07b6a1b07457d6f3250fc1bd/compiler/execution_test.go#L178-L195)仍写归档并调用 `go tool link`。它为编译器库化提供了参考，进程内注册和版本驻留仍需单独实现。

<a id="p11"></a>
## P11 · 预建符号索引

**默认保留启动时读取 ELF。** 对能独立保证宿主身份和索引来源的部署，可考虑只核对 Go build ID 的索引。若每次还需读取整个宿主计算摘要，本次两轮的冷启动都更慢。

[计时驱动](p11/experiment.py)让同一个 ET_EXEC 宿主按 6 个顺序均衡交替，60 个区组各启动 3 个进程，区组内输入顺序相同。冷启动从父进程创建子进程前计至读到首个正确结果。各模式先预热一次，OS 页缓存未清空。初始化在宿主内计时，属于冷启动的一部分。

| 路径 | 首轮初始化 p50 / p95，ms | 首轮冷启动 p50 / p95，ms | 复跑冷启动 p50 / p95，ms | 两轮分别快于 ELF 的冷启动对数 |
| --- | ---: | ---: | ---: | ---: |
| ELF | 58.033 / 98.536 | 75.017 / 120.311 | 71.842 / 110.373 | — |
| 索引 + 完整宿主摘要 | 74.778 / 109.651 | 87.149 / 125.763 | 88.387 / 190.120 | 13/60，13/60 |
| 索引 + Go build ID | 34.077 / 53.743 | 47.349 / 73.049 | 44.013 / 65.204 | 57/60，57/60 |

[首轮分段统计](artifacts/p11/summary.txt) · [独立复跑](artifacts/repeat/p11/summary.txt) · [原始样本](artifacts/p11/samples.csv) · [子进程输出](artifacts/p11/hosts.log.gz)

- **成本。** 首轮 39,109,027 B 宿主预索引 32,223 个名字，索引 1,704,809 B。11 次生成中位数 112.325 ms，含启动与写入，未 fsync。完整宿主摘要中位数 41.246 ms。轻量方案首轮逐对冷启动节省中位数 30.099 ms，但[编号 51 的一组](artifacts/p11/samples.csv#L155-L157)反慢 78.099 ms。若每次构建额外产生一次索引，以这两个中位数粗算，约 4 次启动抵消生成时间，未计分发、验证和存储成本。
- **身份与地址。** [索引](p11/index.go.txt)以 `os.Stdout` 为基准保存地址差，检查侧文件摘要、宿主 build note、指定 ABI、[41 个依赖名](artifacts/p11/required.txt)与 5 个锚点。只有审计模式逐项比较整个 ELF 符号映射，后续类型和 itab 初始化仍要执行。驱动从同一索引计算预期摘要，计时不含该动作，未模拟独立可信分发。Go build ID 本身不足以证明宿主内容未变。
- **失败边界。** [13 组拒绝](artifacts/p11/controls.log)覆盖跨构建、ABI 错误、锚点偏移错误、缺符号、截断、侧文件摘要错误及完整宿主摘要错误。两种模式的区别是最后一项只有完整校验才检查。PIE 在 6 个不同基址上完成了 4 次索引与 ELF 逐项比较、2 次 ELF 自对照，都匹配，但[早期直接走 ELF 的 PIE 执行](artifacts/p11/pie-observation.log)已出现回溯失败，根因未定。最终脚本只复查 PIE 地址与拒绝执行，不重放该崩溃。实际运行支持限于本次 ET_EXEC 构建。

**社区对照。** [QBE 的 genabi0](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/cmd/genabi0/README.md#L1-36)在构建期生成只读 ABI0 地址表，记录模块和源文件版本，适合显式导出的小集合。其边界排除了有 Go 函数体的普通函数。[goloaderbuilder](https://github.com/pkujhd/goloaderbuilder/blob/41a806dea227f2d15b84e21314b7ef7ee66fcc37/examples/runner/main.go#L24-L48)反序列化后仍调用 `RegSymbol`。[Zephyr LLEXT](https://github.com/zephyrproject-rtos/zephyr/blob/9bec3165f1d2e995dc96b8e9bfa4b9487684c643/scripts/build/llext_prepare_exptab.py#L119-L189)也有构建期处理导出符号的实践，但其 ABI 与运行环境不同。

<a id="p12"></a>
## P12 · 缓存复用与直接交接

**先试同一串行编译器中的 SSA 缓存复用，保留归档对照。** 首轮仅复用时每次加载分配的字节数约下降 41%，分配次数从 20,560 降到 20,309，只下降约 1.2%。直接交接缩短输出阶段，但单独开启时，首轮和复跑的 p95 均略高于各自归档基线。两项结合的配对耗时变化中位数为首轮 −11.68%（22/24 组更快）、复跑 −14.62%（21/24）。

| 模式 | 首轮编译 / 其中输出 p50，ms | 首轮至实例化 p50 / p95，ms | 复跑至实例化 p50 / p95，ms | 首轮 B/op | 每 32 次加载的 GC 次数中位数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 00 内存归档 | 4.341 / 0.249 | 5.333 / 9.882 | 5.847 / 11.546 | 3,281,396 | 10 |
| 01 归档 + 复用 | 3.968 / 0.262 | 4.899 / 9.495 | 5.247 / 9.975 | 1,943,487 | 6 |
| 10 直接交接 | 4.066 / 0.047 | 4.839 / 10.765 | 5.528 / 11.862 | 3,137,172 | 9 |
| 11 直接交接 + 复用 | 3.699 / 0.049 | 4.545 / 8.609 | 4.987 / 9.209 | 1,800,095 | 5 |

[首轮摘要](artifacts/p12/summary.txt) · [复跑摘要](artifacts/repeat/p12/summary.txt) · [进程计数](artifacts/p12/processes.csv) · [逐次记录](artifacts/p12/samples.csv)

[四组设计](p12/experiment.py)穷举 24 种执行顺序。每模式 24 个计时进程，各先编译 8 次，再测相同的前 32 个变体（A/B 各 16 个，常量 0–15），未启用容量预留。256 个变体用于独立的正确性验证。表内时延取每组 768 次观测的分位数，配对变化先取进程内中位数再逐组求比。编译含输出，至实例化由编译、解析、后续装载和实例化相加，排除输入构造、发布和首次求值。B/op 取计时进程整段新增分配除 32 后的中位数，包含循环中的构造和结果检查。另有每模式 8 个进程用 `ReadMemStats` 分段观测分配，未混入计时分位数。

- [缓存](p12/build.py)只在 worker 数一致时复用 `[]ssa.Cache`，保留原有 Reset，前端与包状态仍重建。已处理的失败丢弃缓存。每种模式运行 256 份变体，穿插 4 组各 6 个连续错误。两种复用模式各记录 251 次命中。[错误记录](artifacts/p12/verify-11.log)集中在解析与 IR 转换，不能据此承诺任意 SSA、输出或链接中途异常均可恢复。
- [直接交接](p12/image.go.txt)从编译器接收内存结构，跳过完整归档和对象字节流，仍需创建 FuncInfo、编码重定位和辅助项、复制符号数据。`gc.Main` 返回且检查通过后才交给装载器。早期对比发现 [PCData 空表表示不同](artifacts/p12/pre-fix.log)，现按 `goobj.Reader.BytesAt` 的行为返回 nil。
- [比较器](p12/reader.go.txt)在重定位之前比较装载器会读的字段与符号引用，复跑加查五类符号分界。两条归档路径各 256 份与外部参考逐字节一致。两条直接路径各比对 44,800 个符号、27,520 条重定位、1,792 个函数、6,144 个 PCData 槽及 9,984 个 FuncData 槽，包括命名栈图符号的数据和引用。未独立解码每一位指针位图，也未逐项比较最终 runtime 表。四组都[调用了全部变体并复验旧闭包](p12/check.go.txt)，另测 A/B/C 正常和关闭内联两种配置。

**社区对照。** [gorustc](https://github.com/can1357/gorustc/blob/677e2ca0288f2c3e4f91a361a68379c50baa485d/src/cmd/compile/internal/rust/backend/unit.go#L114-L171)从 LSym 拿机器码、PCSP 与重定位，也[复用函数构建器状态](https://github.com/can1357/gorustc/blob/677e2ca0288f2c3e4f91a361a68379c50baa485d/src/cmd/compile/internal/rust/backend/state.go#L11-L63)。其 [foreign frontend](https://github.com/can1357/gorustc/blob/677e2ca0288f2c3e4f91a361a68379c50baa485d/src/cmd/compile/internal/ssagen/foreign.go#L19-L28)明确省去 Go 活性分析和栈图，因此只能借鉴交接和复用机制。

<a id="p13"></a>
## P13 · 批量注册改善查询，容量仍会耗尽

**避免逐函数注册。** 在 10,000 个函数的合成负载中，末端查询首轮从 365 µs 降到 11.5 ns，复跑从 408 µs 降到 13.1 ns。但整批仍需 2,650,112 字节映射，连一个完整版本也放不进 P6 的预算。

[生成器](p13/build.py)每个函数生成 96 B 文本，无内联。每种组宽重复加载同一份[归档](artifacts/p13/archives.txt)，固定一轮内的函数数和文本总量，以 16 个函数一组模拟较小 Wasm 模块。实际测的是注册链长度、分组及其元数据成本，未生成上万个异构业务模块。为测规模，实验关闭 P6 的容量限制。每配置 3 个独立进程，单 P，禁用自适应起始栈。首端取第一份注册中的最低函数入口，末端取最后一份的最高函数入口。每端 7 次，先取进程内中位数，再取三个中位数的中位数。

![按注册粒度对比不同函数总数的末端 PC 查询耗时](artifacts/p13/lookup.svg)

| 函数数 | 每组函数 | 注册次数 | RX + RW | 首端 / 末端 FuncForPC，ns | 末端 100 帧回溯，µs | 含扩栈的首次递归，µs | 挂起 100 帧时 GC，µs |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2,048 | 1 | 2,048 | 16 MiB | 9.8 / 13,532 | 4,053 | 1,657 | 3,413 |
| 2,048 | 16 | 128 | 1 MiB | 9.8 / 237.4 | 90.4 | 35.9 | 1,048 |
| 2,048 | 128 | 16 | 576 KiB | 10.7 / 25.8 | 25.8 | 10.6 | 852 |
| 2,048 | 2,048 | 1 | 532 KiB | 10.3 / 11.8 | 25.7 | 9.2 | 780 |
| 10,000 | 1 | 10,000 | 78.125 MiB | 10.7 / 365,362 | 108,620 | 45,468 | 46,241 |
| 10,000 | 16 | 625 | 4.883 MiB | 10.2 / 4,117 | 1,241 | 504 | 1,809 |
| 10,000 | 10,000 | 1 | 2.527 MiB | 10.2 / 11.5 | 22.5 | 8.7 | 982 |

[首轮全部 14 档](artifacts/p13/summary.txt) · [复跑](artifacts/repeat/p13/summary.txt) · [逐进程空间](artifacts/p13/sizes.csv) · [逐次计时](artifacts/p13/trials.csv)

[测量代码](p13/main.go.txt)验证每个入口及帧名。588 条记录均看到起始栈从 2 KiB 增至 8 KiB。回溯包含抓取与符号化，首次递归含函数执行，GC 是完整 `runtime.GC()` 耗时，不能当作 STW 时长。10,000 函数逐个、16 个一组、整批的 RSS 增量中位数分别约 95.1、8.6、6.8 MiB。基线已读入并保持该组归档存活，整批输入本身约 17 MB，最终 RSS 并非整批最小。同档位 16 个一组的累计装载时间 449 ms，低于整批的 590 ms，大批量并非所有指标都占优。

**额外发现。** [上游构桶](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/ld.go#L502-L530)将末端的排他上界算入桶号。[预留计算](https://github.com/pkujhd/goloader/blob/597f583be1faa4efd9ed8df8d12a56630838af1a/link/ld.go#L549-L558)与它在整桶边界可能相差一个 20 B 桶。128、512、2,048 函数三组的 `pclntable` 分别超预算 16、20、20 B，[实际存储](artifacts/p13/boundary.log)移出预留映射，符合 append 重新分配的行为。没有观察到越界写。实验只将最后一个桶的计算改为使用 `maxpc-1`。6 个边界样例和 42 个计时进程均在预算内。该修正仅在 P13 生效。

**按 P6 预算推算。** 假设空进程、每完整版本需要 `m` 个注册和总共 `b` 字节映射，且无其他扣费。可接纳完整版本数 `K = min(⌊128/m⌋, ⌊1048576/b⌋)`。每小时有 λ 个不同版本时，按均匀到达约 `K/λ` 小时用满可容纳的版本数，下一版会被拒绝。已有驻留或策略拒绝要先扣掉槽数和字节。2,048 个函数按表中顺序分别能装 0、1、1、1 版，10,000 三种分组均为 0。对于 512 个函数，每 128 个一组可装 7 版，若每小时 2 版，约 3.5 小时耗尽。到达率只是示例。建议在注册前检查整版预算，避免只装入半个版本就被迫永久占用容量。

**社区对照。** [Go 1.27.5 的 findmoduledatap](https://github.com/golang/go/blob/go1.27.5/src/runtime/symtab.go#L864-L871)沿 next 线性查找。[modernc.org/jit 的记录](https://gitlab.com/cznic/jit/-/blob/da6d29e9650fbd3ea67deb444059d5118811a8bc/qbe/QBE_ITEMS.md#L2126-2141)在 10,000 个独立模块下报告末端约 45 µs、批量约 30–40 ns。趋势相符，绝对值受机器、模块布局与访问模式影响。[CL 826384 PS12](https://go-review.googlesource.com/c/go/+/826384/12/src/runtime/userframe.go#143)尝试用不可变平衡树承载 user frame 查找，仍有其他登记与生命周期工作。该实验提案不在本次 Go 1.27.5 的执行路径中。

<a id="p14"></a>
## P14 · 真实 MoonBit 额度模块

**相同源代码，两个编译目标，得到不同的兼容结论。** 固定 [limits.mbt](../../syscall/wasm/limits.mbt)、moon 0.1.20261218、moonc `v1.0.0-rc3+59b6157b9`（2026-12-22），两者均使用 `--release --strip`。

| 目标 | 字节数 | 可核对的输入与用途 |
| --- | ---: | --- |
| `wasm` | 2,086 | 重编后与[仓库原件](../../syscall/wasm/limit.wasm)逐字节相同。8 个外部配置全部通过[相同调用序列](artifacts/p14/linear.log)，只作兼容对照 |
| `wasm-gc` | 442 | [实际输入](artifacts/p14/original.wasm)含可变 i32 数组、结构体、全局引用和 start 函数，用于全部 WasmGC 计时 |
| `wasm-gc` 加测试导出 | 472 | [派生输入](artifacts/p14/trap.wasm)只增添 [trap_access](p14/trap.mbt.txt)，让边界索引真正触发数组异常，独立于原模块计时 |

[输入摘要](artifacts/p14/inputs.sha256) · [规范化 WAT](artifacts/p14/original.wat) · [派生 WAT](artifacts/p14/trap.wat) · [源码与核心库比对](artifacts/p14/core.txt)

**本项目前端停在哪里。** [两个独立入口](p14/frontend.go.txt)均拒绝。P7 的摘要准入给出 `unsupported input`，直接调用编译器给出 `unsupported Wasm fixture`。相对 A 样例，首个字节差异在从零开始的偏移 9，即类型段长度 0x17 与 0x22。偏移 10 的类型数为 7，偏移 11 是首个数组类型 0x5e。这是对原始字节的检查，不能声称本地解析器执行到了该数组。Binaryen 打印的 WAT 重新组织了类型，不能拿显示的类型数反推原始段长度。[拒绝之后](artifacts/p14/frontend.log)仍可调用原 B 得到 42，随后加载 C 得到 43，未出现额外注册。

### 功能与实际执行模式

每个通过的配置对原模块和派生模块各用两个独立实例做 [1,602 次有状态对照](p14/cases.py)。每组 522 次 reserve、1,050 次 used、30 次 work。147 次额度不足返回 −1，258 次参数错误返回 −2，均为普通返回值。穿插显式 GC。派生模块单独用 32 和 −1 触发越界，之后核查原实例的索引 1 和 31。没有把普通返回码当作 trap，也没有把拒绝计作可用的解释回退。

| 引擎与固定版本 | WasmGC 结论 | 执行证据与限制 |
| --- | --- | --- |
| Node.js 24.22.3 / V8 13.6.233.17 | 通过 | 检查进程记录到全部 4 或 5 个函数经 Liftoff 编译，部分转入 TurboFan。计时进程没有启用逐函数跟踪 |
| [go-quickjs 2bbdfa8](https://github.com/go-quickjs/go-quickjs/tree/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm) | 编译与解释各通过 | 同一带 `quickjs_jit` 的程序显式选择两种模式。原模块编译函数体 4、解释器准备的函数体 0，派生模块在越界调用之后为 5、0，指令退出 0。解释组分别为 0、4 和 0、5。[统计定义](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit.go#L128-L153)统计函数体和指令退出，不能直接读成调用次数 |
| [achille-roussel/wazero d50c79c](https://github.com/achille-roussel/wazero/blob/d50c79c09032f4d1f456ec8f70eba652c115a17e/experimental/features.go#L41-L50) | 解释通过，优化编译拒绝 | 显式开启 CoreFeaturesGC。优化编译器报告不支持带 struct/array 类型的 GC 模块 |
| [wazero 2ab480b](https://github.com/wazero/wazero/tree/2ab480b55fa408d6b35df97fe32a60d08bd6e201) | 两种模式均拒绝 | 第 0 个类型已报 `0x5e != 0x60`。此处有明确的解析失败位置 |
| [Wago ef57364](https://github.com/wago-org/wago/tree/ef57364b9948fdf9f4ae3046bfc0cd04878f191a) | native 通过 | 原模块报告 3,028 B 代码，GC 根准入 Required 与 Exact 均为真。但 MaximumRoots 为 0，无法推断跨调用活跃根的精确性。两次越界均为通用 TrapBuiltin，未提供唯一的越界原因 |

[引擎检查日志](artifacts/p14/engines.log) · [V8 驱动](p14/v8.mjs) · [Go 驱动](p14/probe.go.txt) · [版本绑定](p14/go.py)

**社区已有实际接入。** [Starshine 的 Go 宿主](https://github.com/jtenner/starshine-mb/blob/908e14a4509dc638d3be9d977922aa0d86d6a758/tools/wago-host/main.go#L209-L240)配置 Wago、编译模块并读取 GC 根准入信息。本次采用相同特性与栈配置，未复现其完整应用。[Wago 自身的判例](https://github.com/wago-org/wago/blob/ef57364b9948fdf9f4ae3046bfc0cd04878f191a/src/wago/spectest_exec_test.go#L2457-L2459)允许数组越界和过大分配都报告 TrapBuiltin。调用前后状态正确能加强本例判断，不能替代专用的错误分类。

### 加载与执行

仅计 442 B 原模块。5 种通过配置各 30 个新进程，轮转顺序。加载窗口从开始编译模块到第一次 `used(0)` 成功，包括实例化和入口准备，排除进程创建、读文件和 runtime 建立。[Wago](p14/wago.go.txt) 在实例化后只建闭包，首次 used 和后续每次 Invoke 才按名称调用。预热使用同一模块的另一个实例。短调用计时取 8,192 对 reserve + used 的平均每对时间，计算取 32 次 work(4096) 的平均每次时间，表中取各进程中位数。

| 配置 | 加载 p50 / p95，µs | 短调用每对 p50，ns | work 每次 p50，µs |
| --- | ---: | ---: | ---: |
| V8 默认 | 1,055.789 / 2,860.237 | 213.166 | 5.896 |
| go-quickjs 编译 | 420.369 / 889.685 | 892.969 | 8.346 |
| go-quickjs 解释 | 216.673 / 484.058 | 712.389 | 35.162 |
| wazero GC fork 解释 | 229.544 / 945.750 | 1,503.491 | 347.440 |
| Wago native | 1,160.760 / 1,893.659 | 3,271.289 | 6.782 |

[首轮](artifacts/p14/summary.txt) · [复跑](artifacts/repeat/p14/summary.txt) · [逐次计时](artifacts/p14/samples.csv) · [计数器与调用日志](artifacts/p14/hosts.log.gz)

**对同一引擎的判断更可靠。** go-quickjs 编译相对解释，按同轮耗时比取中位数，加载为 2.006×，短调用为 1.213×，计算为 0.226×。复跑分别为 2.136×、1.385× 和 0.217×。首轮编译模式在 28/30 轮的计算上更快，在加载和短调用上各只有 3/30 轮更快。首轮和复跑各 30 个编译进程在预热结束时的优化计数均为 0，短调用结束后分别有 29 和 30 个进程的计数为 2。短调用计时包括优化层变化。跨引擎包含 JS 导出调用、Go 函数封装、Wago 按名称 Invoke 等差异。测量反映当前接入成本，不能将差异全部归因于机器码。

### 新模块的整批耗时

**短调用为主时优先试解释模式。计算密集时需要把编译成本和执行收益放在同一批里衡量。** 对 go-quickjs，固定 442 B 模块，在[首轮环境补测](artifacts/p14/series.txt)和[空目录验收](artifacts/validation/p14/series.txt)各运行 14 种负载。每种 30 对新进程，轮换负载次序，每种模式各先跑 15 次。共 1,680 个进程，两批独立归纳。

[驱动](p14/series.go.txt)在创建 runtime 后开始计时，包括编译、实例化、查找导出、首次 `used(0)`、指定对数的 `reserve + used`，最后执行指定次数的 `work(4096)`。单实例无预热，包含按需编译与优化，不含启动进程、读文件、创建和关闭 runtime。直接用 Go API 调用。[复算脚本](p14/series.py)逐行核对余额累计值、计算校验和和执行模式。下表取同一区组中编译耗时减解释耗时的中位数，负值表示编译更快。胜场数均以 30 对为分母。

| 短调用对数 | work 次数 | 首轮环境差值，µs | 编译胜场 | 空目录差值，µs | 编译胜场 |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 1 | +214.760 | 2 | +239.536 | 2 |
| 0 | 4 | +148.325 | 5 | +31.424 | 12 |
| 0 | 8 | −88.496 | 20 | −21.842 | 17 |
| 0 | 16 | −259.306 | 24 | −303.159 | 26 |
| 0 | 32 | −593.258 | 28 | −717.162 | 30 |
| 1,024 | 0 | +453.312 | 4 | +214.591 | 6 |
| 1,024 | 8 | +164.466 | 12 | +121.290 | 12 |
| 1,024 | 16 | −376.503 | 20 | −228.924 | 19 |
| 1,024 | 32 | −813.578 | 28 | −758.896 | 25 |
| 1,024 | 128 | −3,320.387 | 30 | −3,560.461 | 30 |

在所测离散点上，不加短调用时，两批差值中位数在 4 与 8 次计算之间变号。先做 1,024 对时，在 8 与 16 次之间变号。**不能把变号位置直接写成切换阈值。** 按进程启动先后再分组，[空目录数据](artifacts/validation/p14/series.csv)中 1,024 对加 8 次计算时，编译先跑仅赢 3/15，后跑赢 9/15。[首轮环境](artifacts/p14/series.csv)对应 7/15 和 5/15，顺序差异的方向未复现。增加到 32 次计算，两批的两个顺序各自均有至少 12/15 对编译更快。此处的计算是固定长度的整数循环，不代表任意 WasmGC 函数。

## 空目录验收

在同一台机器上清空 `LAB` 和 `MOON_CACHE` 环境变量后，执行了一次 [完整流程](artifacts/validation/run.log)。从新的临时目录准备 SDK、第三方源码和 P0–P7，再按顺序运行 P8–P14。这轮用于检查可复现性，未换 CPU、操作系统或 Go 版本。

| 阶段 | 独立观测 |
| --- | --- |
| [P8](artifacts/validation/p8/summary.txt) | 动态 Hold 默认命中 5/5，三段循环内抢占 5、90、167 次，标记区间内 5 次。Drop 和 Early 各 5 个窗口均未见存活 |
| [P9](artifacts/validation/p9/) | 原路径再次出现快照 panic。修复后缺符号回到 1 槽 8,192 B，加载 C 后为 2 槽 16,384 B |
| [P10](artifacts/validation/p10/summary.txt) | 普通宿主 39,068,782 B，两个 sweep 各比对并装载 256 份，拒绝 24 次。第一份参考归档 22,708 B，[单字节反例](artifacts/validation/p10/mismatch.log)在偏移 22,707 检出 |
| [P11](artifacts/validation/p11/summary.txt) | 完整校验快于 ELF 的冷启动为 11/60，轻量校验为 58/60，逐对节省中位数分别为 −13.785 和 26.693 ms |
| [P12](artifacts/validation/p12/summary.txt) | 两项合用快于基线 21/24，配对变化中位数 −14.44%。单独直接交接的 p95 这次从 13.28 降到 12.88 ms，方向与前两批相反，不能据此断定尾延迟必然改善或恶化 |
| [P13](artifacts/validation/p13/summary.txt) | 10,000 函数逐个、16 个一组、整批注册的末端查询为 416.95 µs、4.14 µs、13.49 ns。三种布局的映射均超出 P6 的预算 |
| [P14](artifacts/validation/p14/summary.txt) | 线性目标通过 8/8 种外部配置，WasmGC 通过 5/8 种。go-quickjs 编译与解释的计时比中位数分别为加载 2.026×、短调用 1.424×、计算 0.230× |

## 取舍与继续条件

1. **只需运行这份额度逻辑时**，优先保留可重建的 `--target wasm` 和现成 wazero 作为兼容基线。先用业务输入测量加载时间、短调用耗时、内存占用和部署体积。P14 对线性目标只验证了功能，尚不能按速度在两个目标之间排序。
2. **必须消费 WasmGC 时**，用 V8 默认模式和 go-quickjs 解释模式交叉验证语义，按实际调用组合再选编译模式。若业务需要区分具体陷阱，Wago 的通用错误仍需处理。先在两个实例上核对成功、普通错误、陷阱及陷阱后的状态，再将结果纳入性能比较。
3. **确实需要 Go 原生栈时**，只在本次固定版本、ET_EXEC、可信输入、单写者环境继续。下一步让前端按类型和指令处理 442 B 的真实模块与 472 B 的派生模块，通过同一组状态和陷阱对照。不能靠新增摘要分支返回预置结果。保留 A/B/C、P8 活引用和 P9 失败结算回归。若这个门槛未过，先停下索引和直接交接优化。
4. **扩大使用前**，须解决注册与 runtime 读取的同步依据，先按整版预留容量，再发布。若现有额度容不下一个完整版本，或换进程频率超过业务允许范围，应限制驻留或使用其他引擎。本次没有验证安全卸载，也没有把多个独立 overlay 串成一个 SDK。
