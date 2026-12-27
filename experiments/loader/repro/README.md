# 在独立目录复跑加载实验

[实测与限制](../REPORT.md) · [已保存的数据](../artifacts/README.md) · [执行顺序](stages.sh)

从仓库根目录选择对应命令。

```sh
make loader-check       # 约 1 秒，仅用 Python 标准库复算已发布记录
make loader             # 一轮 P0–P7，联网下载工具链和上游源码
```

离线命令等同于 `python3 experiments/loader/check.py`，使用 Python 3.9+。它在临时目录重建逐进程日志，核对固定输入、正反例、两次 256 份归档比对、驻留计数、三轮历史 P7 样本和独立的发布验证数据。用默认 Python 模式运行，`-O` 会禁用断言。

**完整复跑仅用于受信任的本地实验。** 它会编译并在宿主进程中执行原生代码，使用特定 Go 版本的内部接口，不提供 Wasm 沙箱。宿主依赖未剥离符号的自身 ELF。请使用可丢弃的 Linux/amd64 开发环境，保留足够空间容纳多份 SDK、构建缓存与跟踪数据。测试使用 4 个逻辑 CPU、16 GiB 内存上限。建议预留 8 GiB 临时空间。

## 运行条件

- Bash、Python 3.10+、Git、curl、tar、GNU coreutils 和 sed、GCC、binutils、strace、Node.js 24+。测试进程需可访问 procfs、跟踪自己启动的子进程、使用可执行映射。插件对照从 `/usr/bin:/bin` 查找系统链接工具。
- 需要访问 GitHub、Go 官方下载和 Go 模块服务。SDK 存档按 SHA-256 验证。[加载器和编译器](setup.sh)与[外部引擎](comparison/getcontrols.sh)均锁定提交。原始实验使用 Go 1.27.5、GOAMD64=v1、GCC 14.2.0 和 Node.js 24.22.3。
- [入口](../run.sh)按[清单](compiler.sha256)从本仓库复制 `experiments/compiler` 中的 11 个文件，核对与提案版本一致。临时目录位于 `TMPDIR` 或 `/tmp`，需要支持执行程序。脚本不改用户的 GOROOT。执行时选择已安装的 Git 和 Node.js，Go 则使用校验后的独立副本。

`make loader` 会打印 `Loader replay directory`。每次启动都会创建新目录。失败时检查该目录里的 `logs/`，不要把已有结果当成当次的通过记录。脚本保留临时目录供排查和补跑，结束后可自行清理。以下命令都在这次生成的目录内执行。

```sh
python3 verify.py                           # 检查当次的扁平 logs/ 记录
python3 comparison/summarize.py             # 重算当次摘要，重写 logs/p7-samples.csv
bash p7clean.sh > logs/p7-cleanbuild.log 2>&1  # 可选，首次空缓存重建并 cmp
bash p0old.sh                              # 可选，另取 Go 1.21.13，修改隔离副本
bash p2eh.sh                               # 依赖上一条，复查旧版栈增长与恢复
```

每次完整复跑执行一组 60 对新进程。三轮历史数据对应不同目录或修订，不能用三次相同代码的运行重建这些旧二进制。复跑从一开始使用修复版，不重放曾导致运行时终止的旧错误。Go 归档可能包含源码位置，逐字节相等只要求在同一轮、同参数、同路径的编译器之间成立。计时不会作为正确性的通过门槛。

## 源码和验证顺序

| 阶段 | 入口和输出 |
| --- | --- |
| P0 | [两个 goloader 基线](p0.sh)都预期在关闭 CGO 时构建失败，脚本检查首个诊断。[拆出 CGO 的对照](p0extra.sh)与[Hotgraft、Sonic](p0community.sh)分别运行 |
| P1–P3 | [静态与动态共用的 Go 样例](probes/)在临时目录成为 `work/lab` 模块。[P1](p1.sh) 生成归档与重定位清单，[P2](p2.sh) 比较调用链，[P3](p3.sh) 复跑三种 GC 配置。[只读插桩](sizeprobe.sh)单独测栈容量 |
| P4 | [未插桩组](p4.sh)计时，[插桩组](p4inside.sh)在 GC 前后采集栈。[汇总程序](p4summary.py)对 trace 中每次抢占状态迁移只计一次，并核对 PC 在动态代码内。运行时调度噪声可能导致判据未满足，保留当次结果 |
| P5 | [外部参考编译器](p5ref.sh)预生成归档。[构建脚本](compiler/prepare.py)在 SDK 副本内装配[编译器适配器](compiler/adapter.go.txt)和[串行测试宿主](compiler/host.go.txt)。[驱动](p5.py)向候选发送参考字节，仅供比较，加载器接收本次 Compile 的返回值。[交叉检查](p5verify.py)核对顺序、摘要、错误、子进程和文件访问 |
| P6 | [发布与计费](compiler/host6.go.txt)只允许一个写者。受监督的[四轮压力测试](p6.sh)保留旧映射，[汇总程序](p6summary.py)检查内存、旧元数据和动态 Eval 的采样记录 |
| P7 | [原插件宿主](p7control.sh)和[两个统一计时的宿主](p7build.sh)复用原断言。[缺失符号回归](comparison/rollback.py)单独构建。[驱动](comparison/driver.py)依次执行语义对照、跟踪、预跑与计时。最后检查 [V8 强制 GC 组](comparison/v8.mjs)和[社区引擎](comparison/community.py) |

## 修改来源

[四份补丁](patches/)基于 [pkujhd/goloader 597f583](https://github.com/pkujhd/goloader/tree/597f583be1faa4efd9ed8df8d12a56630838af1a)，依次处理纯 Go 归档、内存输入与权限切换，普通 defer 的恢复偏移，只读栈图观测，以及缺失的 FUNCDATA 槽。编译器集成阶段另加入保留注册模块和计费逻辑。参见[第三方材料](../../../NOTICE.md)及[许可文本](licenses/)。仓库不包含 SDK、上游仓库副本或可执行产物。
