# P22 复核与 P23 的选题依据

2026-12-27 UTC · [P22 报告](../p22/REPORT.md) · [实验前约定](../p22/PLAN.md) · [配对判定](../p22/records/decisions.csv)

**接受 P22 研究结论，暂缓合入融合补丁。** 下一轮先测 go-quickjs 的 `wasm` 包（J）实际能运行哪些 MoonBit 程序。必须保留官方 wazero 时，保留受限转换层加 Wazevo（L-C）作备选。没有新证据要求修改 Wazevo 后端或重启运行期嵌入 Go Compiler 的 G。L-Q 继续冻结。

## 哪些结论已复核

基线为 [`c701bc75acfe`](https://github.com/xowenx/wasm-go-jit/commit/c701bc75acfebae38df13606d1d1c6ca76cb41f8010da616dfebb90b5aebe896)。对[首轮](../p22/records/first/processes.jsonl.gz)和[次轮](../p22/records/second/processes.jsonl.gz)归档独立复算，核对了 1,080 个计时进程、24 个独立诊断进程、630 行配对统计与 18 项方向判定。未重新计时。环境为 Linux/amd64、Go 1.27.5、`CGO_ENABLED=0`、P=4，业务计时关闭 `WithCloseOnContextDone`。

[唯一实测补丁](../p22/fusion/path.patch)把 `global.get → ref.as_non_null → struct.get → array.len/get/set` 降为一次私有调用，只允许无副作用、不会 trap 的有限 i32 参数计算。宿主在一次调用内借用对象，保留可扫描的 Go 强根。每对成功的 `reserve + used` 从 24 次调用降为 6 次。减少跨界、减少临时编号、改变产物大小同时发生，无法分别估价。`nodes` 中的两个 `copy` 加一个 `set` 只作了分析。

| 同一 442 B 原件，原 L-C → fused，各侧 p50（ms） | 第一轮 | 第二轮 |
|---|---:|---:|
| 热短操作 1,024 对 | 2.837 → 1.191 | 3.043 → 0.991 |
| 完整 1,024 对 | 4.005 → 1.974 | 4.138 → 2.312 |
| 完整 1,024 对，另加 128 次计算 | 5.711 → 3.135 | 4.826 → 3.025 |

热短操作两个 p50 比值为 2.38 和 3.07。另与 J-C 独立配对时，热短操作首轮 AB、BA 方向相反。两个完整点均由 J-C 领先。完整窗口从 runtime 就绪后接收字节开始，包含转换、绑定、编译、实例化和业务。它排除了进程启动。

**常驻实例值得保留为问题。** 在另加 128 次计算的同一组 J-C 配对中，逐进程取 `total_ns - first_ns`，再按实际顺序配对。下表为 `fused − J-C` 的配对差中位数，单位 µs。负数表示 fused 较快。

| 窗口 | 第一轮 | 第二轮 |
|---|---:|---:|
| 到首次结果 | +693 | +684 |
| 首次结果之后 | −202 | −266 |
| 全程 | +623 | +524 |

分段中位数不能相加。第二行是事后分析，首轮 AB 为 +28 µs，BA 为 −342 µs，未满足[两轮分顺序判据](../lab/series.py#L30-L55)。它也没有预热。不能据此宣布常驻实例胜出。J-C 的编译可以延迟至执行期间，单看 `compile_ns` 会混淆工作发生的时点。

[原版](../p22/records/L-C/semantic.json.gz)与[候选](../p22/records/fused/semantic.json.gz)各 31 个语义进程。在普通和诊断两组中，每组两侧分别执行 9,262 项差分动作，含 524 个预期 trap。按结果、状态、清理和错误首行比较一致。保留故意漏根和错绑反例。两侧共用同一前端，不能将一致性当成全规范证明。

## 为何下一轮先补输入

对照 [MoonBit 构建脚本](https://github.com/xowenx/wazero/blob/e57fba1f30bdd73a299be22877d42fa3d65868bd/.github/scripts/upstream/programs.sh) 与 CI 51980347609 的原规模 SHA-256 清单，逐函数解码 Type 和 Code section。检查[匹配器的必要条件](../p22/fusion/path.patch#L22-L31)，即连续三条取值指令后，所取字段必须是元素为 i32 的数组。只统计指令边界，不数原始字节模式。以下均为静态位置数。

| WasmGC 输入 | 字节 | 三指令前缀 | 满足字段类型 | 主要特征 |
|---|---:|---:|---:|---|
| [limits 对照](../../loader/next/artifacts/p14/original.wasm) | 442 | 6 | 6 | P22 产物确认 6 处完整命中 |
| fib | 235 | 0 | 0 | 递归计算 |
| loop | 196 | 0 | 0 | 无 GC 类型的负对照 |
| fft | 3,409 | 0 | 0 | f64 数组、sin/cos |
| quicksort | 2,064 | 0 | 0 | 局部引用、call_ref |
| soli | 1,730 | 24 | 0 | 多层数组、引用字段 |
| takc | 325 | 0 | 0 | 递归计算 |
| taku | 393 | 0 | 0 | 三字段 struct、递归分配 |

对照命中偏移为 173、190、219、258、295、312。外部原规模模块中，**0/7 具有这条规则所需的类型前缀**。这一比例只描述规则的适用面，不能解释为引擎通过率、运行时热点比例或优化收益为零。

[soli](https://github.com/moonbitlang/benchmark/blob/6327bf882f1ca060e236727cd96b80e7f42627f2/soli/soli.mbt) 的 24 处中有 12 处取 i32 标量，12 处取元素为引用的数组。单独查找 `local.get → struct.get` 且字段为 i32 数组，quicksort 有 33 处，soli 有 10 处。它们还没有经过完整规则、动态频率、所有权或开销验证。六个含 GC 类型的程序还包含打包的 i16 数组，超出[当前 L 前端](../lab/README.md#L27-L34)的范围。必须区分前端拒绝和 Wazevo 后端能力。

## 保留的风险

- [单 P 校准](../p22/records/calibration/fused/schedule.json.gz)中，候选四次强制 GC 均在调用中请求、调用后返回。等量加长两侧观测窗口后，候选 P=1 组为 4/4。执行时间缩短足以影响观测，尚未排除调度影响。没有 GC 完成或取消时延保证。
- [J 的边界](../p22/REPORT.md#L268-L274)包括短调用预取消、逻辑清空后物理根残留、宿主传回具名 GC 对象和代码预算。对受信任输入、数值边界的结果保留条件。
- [L 的编号](../lab/roots/roots.go#L59-L77)按进程单调发放，超过 32 位空间会失败。融合可以降低消耗，无法解决生命周期问题。

P23 先查清应用能否正确运行、实际走过什么执行路径、成本集中在哪一段。若出现新缺口，依据首个可复现原因选下一项实验。
