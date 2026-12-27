# 如何读取已保存的观测

[结论](../REPORT.md) · [验证脚本](../check.py) · [复跑](../repro/README.md)

本目录按 P0–P7 归档 2026-12-26 UTC 的实验。P0–P6 以可核对关键判断的日志、摘录与汇总为主。去掉重复的构建输出、完整调用栈、原始进程跟踪、profile 和二进制。`<lab>` 指当轮临时目录，`<pid>` 代表省略的进程号。地址按用途保留相对偏移、是否位于映射内或是否移动。汇编中的 PC 偏移和函数数据哨兵仍保留原值。完整复跑在新目录产生原始文件。

| 路径 | 可以核对的内容 |
| --- | --- |
| [p0](p0/) | 两个上游的构建失败、CGO 开关对照和三种样例的退出码。Hotgraft 与 Sonic 的上游测试结果。Go 1.21.13 单列 |
| [p1](p1/) | 两个入口的结果、6 项拒绝、重定位与内存权限摘要。`p1-repeat.csv` 每行对应一次额外的进程运行 |
| [p2](p2/) | 正常与 panic 路径，普通 defer 修复前后的偏移。`sizeprobe.log` 同时覆盖 P2 和 P3 的独立栈容量插桩 |
| [p3](p3/) | 三组强引用与释放对照，标记期 Store，工厂分配和调用点栈图。`pcOffset` 相对动态 Hold 的入口 |
| [p4](p4/) | 不带跟踪的主测、带栈采样的辅助组、无调用循环的汇编和解析 trace 得到的事件计数。暂停列为一次试验的 PauseTotalNs 差值 |
| [p5](p5/) | 参考编译器和两轮宿主的每份归档大小、摘要及错误，另列构建与[文件访问摘要](p5/file-access.txt)。完整字节比较由复跑宿主执行 |
| [p6](p6/) | 4 轮各自的内存与调用统计。`saved_func_offset_in_old_rw` 是保留的 runtime.Func 地址减去旧数据映射的起点 |
| [p7](p7/) | 语义、分配、[进程和文件访问](p7/file-access.txt)、社区对照、构建代价、[集成失败摘录](p7/p7-before/)及三轮计时。`regression.log` 记录修复后重新运行的阶段 |

`file-access.txt` 从单独的跟踪轮次汇总。`execve=1` 包含启动被测宿主本身，`clone_calls` 包含运行时创建的线程。`matched_artifact_or_write_flags` 只统计[检查脚本](../repro/p5verify.py)列出的产物文件和写入标记。所列访问次数只覆盖采集的系统调用与具体样例。

## P7 配对计时

| 轮次 | 原始进程输出 | 每次加载 | 统计 | 构建 |
| --- | --- | --- | --- | --- |
| 首轮 | [120 份](p7/primary/hosts.log) | [CSV](p7/primary/samples.csv) | [摘要](p7/primary/summary.txt) | [清空编译缓存后重建](p7/p7-cleanbuild.log) |
| 独立目录复跑 | [120 份](p7/repeat/hosts.log) | [CSV](p7/repeat/samples.csv) | [摘要](p7/repeat/summary.txt) | [复用编译缓存](p7/repeat/p7-build.log) |
| 修正失败清理后 | [120 份](p7/guard/hosts.log) | [CSV](p7/guard/samples.csv) | [摘要](p7/guard/summary.txt) | [清空编译缓存后重建](p7/guard/p7-cleanbuild.log) |

另存一轮[发布脚本验证](p7/validation/)。它从干净导出目录启动，在生成 P5 宿主时就加入失败清理保护。该轮[逐进程记录](p7/validation/hosts.log)、[CSV](p7/validation/samples.csv)和[统计](p7/validation/summary.txt)参与离线检查，与上表三轮分别汇总。

每轮都有 `plan.json` 和 `failures.json`。`hosts.log` 按调度顺序原样拼接 120 份成功进程的测量日志，含监督器写入的 `PROBE` 行。插件的 stderr 只重复打印各输入的 Wasm IR，未收录。每组进程使用同一输入顺序，各路径轮流先运行。每条路径、每个模块有 20 个进程首次加载样本和 40 个进程预热后的未命中样本。进程级指标在 CSV 中出现三行，汇总时每进程只计一次。

- `PROBE` 依次给出路径、输入顺序、配对编号、启动到读到首个正确结果的 ns 数和退出状态。`FIRST` 是该结果。`INIT` 表示宿主路径的初始化耗时。
- `MISS` 依次给出模块名、编译、链接、注册与发布、就绪、首次求值、10,000 次调用的总耗时，最后是内存归档字节数。各耗时单位为 ns。就绪为同一时间窗口直接计时，等于该样本的前三阶段之和。
- `HIT` 给出模块名和 101 次缓存命中的耗时，单位为 ns。每次含创建新实例和发布。它们共享进程，不能视作独立的启动样本。
- `MEM` 依次是释放空闲堆页后的 RSS、宿主 VmHWM、HeapAlloc、guest 映射和其中的 pclntab，单位为 B。VmHWM 不包含链接子进程。插件组的归档与 pclntab 未测，原记录以 0 占位，CSV 留空。

`make loader-check` 会在临时目录拆出每个进程的日志，重跑[统计程序](../repro/comparison/summarize.py)并逐一比对 CSV 和摘要。中位数取中间两项平均值，p95 取排序后第 ⌈0.95n⌉ 项。计时区间、样例外推限制和各轮差异见[实测报告](../REPORT.md)。
