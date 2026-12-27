# 独立复跑 · 2026-12-27 UTC

在 [5bce02abb29b](https://github.com/xowenx/wasm-go-jit/commit/5bce02abb29bfb3f9cf644d6d9b5da855a1864147c14538116d5a6f879ccb0fb) 依次执行三个入口，沿用首轮工具链及预填充的模块缓存，`GOPROXY=off`。每次使用新的工作目录。命令见[总报告](../../../REPORT.md#复跑)。

| 入口 | 时间 UTC | 驱动阶段 | 记录和进度 |
|---|---|---:|---|
| full | 11:08:09 到 11:14:12 | 30 / 30 | [完整流程](full.tar.gz) · [进度](full-progress.json) · [独立的 P21 目录](p21/) |
| p15j | 11:14:12 到 11:15:27 | 11 / 11 | [独立入口](p15j.tar.gz) · [进度](p15j-progress.json) |
| p16 | 11:15:27 到 11:16:37 | 11 / 11 | [独立入口](p16.tar.gz) · [进度](p16-progress.json) |

各包保留实际生成文件的相对路径、字节及驱动输出 `run.log`，不保留机器的文件所有者和时间戳。`full` 的 `lab/p21/` 单独放在本目录的 `p21/`，方便直接查看[负载证据](p21/eligibility.csv)、[逐次结果](p21/samples.csv.gz)、[完整观测](p21/processes.jsonl.gz)和[逐序统计](p21/paired.csv)。[校验清单](SHA256SUMS)涵盖三个包和[运行前离线检查](check.log.gz)。这些记录与[首轮](../final/)分开。

**驱动完成不代表每条试验通过。** 完整复跑中，P19 为 68 通过、1 失败，P20 主对照为 190 通过、4 明确拒绝，预取消为 43 通过、20 失败。详见包内 `lab/p19/roots.csv`、`lab/p20/comparison.csv`、`lab/p20/differences.json` 和 `lab/short/results.csv`。单项入口只包含所选后端的基础驻留与对应调度。

从仓库根目录运行以下只读检查。第一条在临时目录恢复各包和 P21，核验摘要、进度、P15-J 或 P16 的独立对照、驻留和调度，并重建完整复跑的各阶段证据表。第二条仅从第二轮原始记录独立复算 P21。两条都已纳入顶层 `check`。

```sh
python3 -B experiments/wasmgc/lab/verify_replication.py
python3 -B experiments/wasmgc/lab/recount.py experiments/wasmgc/lab/records/replication/p21
```
