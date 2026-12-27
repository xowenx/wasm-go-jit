# 复跑与记录说明

[结论和社区对照](README.md) · [评审判据](../REVIEW.md) · [P0–P7 环境](../repro/README.md)

## 从仓库根目录运行

```sh
make loader-next-check      # Python 标准库，离线复算发布数据
make loader-next            # 联网，空目录开始，先准备 P0–P7，再依次执行 P8–P14
```

已有本版本 `make loader` 成功产生的目录时，可将该次打印的 `Loader replay directory` 的绝对路径传给 `LAB`，跳过重新运行 P0–P7。使用自己建立并信任的目录，脚本会读取其中的 SDK、源码、环境设置和编译结果。

```sh
LAB=/tmp/wasm-go-loader.XXXXXXXX make loader-next
```

[总入口](run.sh)创建新的 `P8-P14 replay directory`，只把脚本、模板与必要输入复制到其下。历史记录不参与生成新的结果。复用 LAB 时会使用其 Go 构建缓存、模块缓存和临时空间。仓库、用户安装的 GOROOT 和 P0–P7 源文件不变。脚本保留现场，定位失败时先读 `logs/stage-编号.log` 和对应的 `logs/p编号-build.log`。分项脚本向所在副本的 `artifacts` 写入，请从总入口启动。

### 运行条件

- 离线检查使用 Python 3.10+、无 `-O` 优化的解释器。它重算记录和统计，不执行归档中的原生代码。重新解析 P8 二进制 trace 另需 Go 1.27.5。
- 完整实跑需要[原环境依赖](../repro/README.md#运行条件)、GNU make、gzip、bubblewrap、可用的 PID 和挂载隔离，以及本机子进程跟踪能力。P10 无法建立隔离时会失败。使用可丢弃的 Linux/amd64 开发环境，允许 procfs、原生可执行映射和运行临时目录内的程序。原生样例拥有宿主权限，实验不提供面向不可信代码的沙箱。
- 测试环境为 Debian 13，CPU 配额 4 核、内存上限 16 GiB，Go 1.27.5，GOAMD64=v1，Node.js 24.22.3。建议临时空间至少 12 GiB。P8、P13 固定单 P。P9–P12 和 Go 引擎对照使用 4 P。实跑按阶段串行，比较多轮时保留各自的样本，不合并为同一次试验。
- 需要访问 GitHub、Go SDK 与模块服务、MoonBit 发布站。Go 引擎沿用[固定提交](../repro/comparison/getcontrols.sh)，Wago 的模块版本和 [go.sum](p14/wago.sum) 单列。MoonBit [下载脚本](p14/setup.sh)校验两个固定 tar 包和 [19 项工具](p14/tools.sha256)。若已下载，可用 `MOON_CACHE` 指向同时含有 `moonbit-linux-x86_64.tar.gz` 和 `core-1.0.0-rc3+59b6157b9.tar.gz` 的目录，校验仍执行。

### 单独复核一次实跑

将 `run` 改为总入口打印的 P8–P14 目录。P8 的最后一步使用 PATH 上的 Go 1.27.5，也可将该轮 LAB 的 `tools/go/bin` 放在 PATH 前面。

```sh
run=/tmp/wasm-go-next.XXXXXXXX
lab=experiments/loader/next
data="$run/tree/experiments/loader/next/artifacts"
python3 "$lab/check.py" --replay "$data"
python3 "$lab/p8/recheck.py" "$data/p8"
python3 "$lab/p14/series.py" "$data/p14"
```

用 `python3 experiments/loader/next/p8/recheck.py` 可直接从首轮原始 trace 重建窗口。临时解压后使用 `go tool trace -d=parsed`，并重新核对逃逸分析与两个循环指令来源。没有命中目标窗口的单次试验按 0 记录，默认组若完全没有有效窗口则报证据不足。不同运行的调度事件数、程序地址、页缓存状态和耗时会变化。不同工作路径还可能改变归档内容和 ELF 大小。字节一致性以当轮参考编译器为准。

## 如何核对每项记录

[首轮](artifacts/)是单项探索数据，[复跑](artifacts/repeat/)复用 P0–P7 基线，重新建目录生成 P8–P14。P10 的单字节反向对照和 P14 线性内存对照在这两批的原宿主上补测。复跑还加强了五类符号分界与陷阱后状态检查。[空目录验收](artifacts/validation/run.log)独立准备 SDK，重新跑过 P0–P14。其 [P7 的 60 对记录](artifacts/p7/fresh/)与后续阶段的 [P8–P14 记录](artifacts/validation/)分开保存。首轮环境补测和空目录验收各有一组 840 进程的 P14 新模块负载。各批分别核算，不合并时延样本。

默认的 `make loader-next-check` 会核对全部三批和两组新模块负载，另从首轮 CSV 重建并比对 P13 图。手工复核可在仓库根目录运行以下命令。

```sh
lab=experiments/loader/next
python3 "$lab/p13/chart.py" | cmp - "$lab/artifacts/p13/lookup.svg"
python3 "$lab/p14/series.py" "$lab/artifacts/p14" --by-order
python3 "$lab/p14/series.py" "$lab/artifacts/validation/p14" --by-order
```

| 范围 | 关键文件与核查方式 |
| --- | --- |
| P7 | [audit.py](audit.py)复算四批历史数据，匹配 [baseline.txt](artifacts/baseline.txt)。原 [loader-check](../check.py) 另核对逐进程日志 |
| P8 | [窗口与汇总](artifacts/p8/)包括 4 份压缩 trace、摘要、编译器输出、静态指令与逃逸分析。`during` 覆盖请求到返回，`in_mark` 只覆盖其中的并发标记 |
| P9 | [原始与修复日志](artifacts/p9/)保留同一接口的直接调用、四项失败和压力回归。[系统调用复算](p9/check_calls.py)按线程拼合跟踪记录，逐个匹配双页分配、保护与释放 |
| P10 | [构建与执行](artifacts/p10/)包括覆盖清单、依赖、对照归档的长度及摘要、两次 sweep、失败摘要和从应用 exec 开始的 syscall trace。内存逐字节比较发生在实跑进程中，离线只能核对日志与摘要 |
| P11 | [原始记录](artifacts/p11/)包括身份检查、生成时间、新进程输出和 CSV。`cold_ns` 由父进程计时，只写入 CSV。其他分段可从子进程输出重算 |
| P12 | [验证与计时](artifacts/p12/)区分验证、时延、逐段分配三类进程。`emit_ns` 已包含在 `compile_ns` 里。`finalize_ns` 是装载总时长扣除解析，含链接和登记 |
| P13 | [逐进程记录](artifacts/p13/)包含每组归档、布局、端点、栈大小与 GC。`idle_gc_ns` 在同一轮两个端点行中重复，只计一次。页映射不与其中的 pclntab 再相加 |
| P14 | [输入与对照](artifacts/p14/)包含二进制、WAT、摘要、前端拒绝、引擎模式、宿主输出与调用计时。`state_ns` 和 `work_ns` 是整批总时间。另用 [series.py](p14/series.py) 检查新模块完成不同工作量的总耗时 |

空目录验收的 [P10 构建摘要](artifacts/validation/p10/build.log)去掉了行尾空白。[P14 工具校验](artifacts/validation/p14/setup.log)保留 MoonBit 版本和工具摘要核验结果。新模块数据的 `--by-order` 选项按每对进程中先运行的模式分组，每组 15 对。

P11 的 [PIE 早期失败](artifacts/p11/pie-observation.log) 和 P12 的 [PCData 区别](artifacts/p12/pre-fix.log) 是修复前的摘录。P12 摘录把工作路径归一为 `$NEXT`。最终脚本只验证已加保护和修复的版本。P9 则有意保留能捕获的原始快照异常。计时胜负不作为测试通过门槛。

## MoonBit core 版本证据

[SDK 包摘要](https://cli.moonbitlang.com/binaries/1.0.0-rc3%2B59b6157b9/moonbit-linux-x86_64.tar.gz.sha256)与下载内容相符。核查时单独请求 core 对应的摘要文件返回 HTTP 403。脚本锁定的是实测指纹。将 core 与 [GitHub 标签 1.0.0-rc3 所指源码](https://github.com/moonbitlang/core/tree/d104911bea55fa9aa6b76ccc9fecb2348ea79eeb)比对，[1,726 个 .mbt 和 171 个 moon.pkg 逐字节相同](artifacts/p14/core.txt)。SDK 包多出 `symbols.jsonl`，共有文件中只有 `moon.mod` 不同。该核对不能证明归档的发行签名。

已有这两个 tar 包时，以下命令只读比较源文件，不解包到仓库。GitHub 源码包可取自[对应标签](https://github.com/moonbitlang/core/archive/refs/tags/1.0.0-rc3.tar.gz)。

```sh
python3 experiments/loader/next/p14/core.py \
  'core-1.0.0-rc3+59b6157b9.tar.gz' core-1.0.0-rc3.tar.gz
```
