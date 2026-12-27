# P23 · MoonBit WasmGC 的兼容性和实际执行路径

[实测与选择](REPORT.md) · [P22 复核](P22_REVIEW.md) · [计时约定](PLAN.md) · [输入摘要](corpus.sha256) · [首次采集](records/) · [独立复跑](replica/)

唯一问题是，Go 宿主直接执行 MoonBit 产出的 WasmGC 时，现有 go-quickjs 的 `wasm` 包在什么条件下够用。仅新增测试负载、执行驱动和观测。沿用 [P21 受限前端](../lab/README.md#L27-L34)、[P21 构建脚本](../lab/build.py)和[既有分派探针](../direct/instrument.py)。没有修改发布用引擎、引入运行时 Go 编译器、启用 CGO 或 Go plugin。P22 候选补丁没有进入本轮路径。

## 只读复核

在仓库的 `experiments/wasmgc/p23` 下执行。Python 3.12 标准库即可，无需下载 guest 或 Go 依赖。

```sh
sha256sum --check --quiet SHA256SUMS
python3 -B verify.py records
python3 -B verify.py replica
python3 -B compare.py
```

[verify.py](verify.py) 按已公布的观测校验输入、模式、二进制摘要、失败阶段、状态、分派、重复调用、取消以及计时顺序。按样本重新生成 CSV 并与归档逐行比对。特意校验历史失败可以及时发现结果变化。若未来版本修复了问题，复核会要求调查差异，不能据此认为修复后发生了回归。拒绝加载、未中断和语义通过在报告中分开统计。

## 复跑

Linux/amd64，Go 1.27.5、Node v24.22.3、Python 3.12.14、MoonBit `moonc v1.0.0-rc3+59b6157b9`。需要可以执行 JIT 生成代码的环境。下列命令在两个仓库根目录位置分别为 `$JIT` 和 `$WAZERO` 时可用。请使用独立的 [xowenx/wazero 锁定提交](https://github.com/xowenx/wazero/tree/e57fba1f30bdd73a299be22877d42fa3d65868bd)。已有匹配清单的 inputs 可复用。

```sh
set -euo pipefail
test "$(git -C "$WAZERO" rev-parse HEAD)" = e57fba1f30bdd73a299be22877d42fa3d65868bd
work=$(mktemp -d)
cd "$JIT/experiments/wasmgc/p23"
bash "$WAZERO/.github/scripts/upstream/programs.sh" "$work/inputs"
(cd "$work/inputs" && sha256sum -c "$JIT/experiments/wasmgc/p23/corpus.sha256")

# 在子 shell 内准备规则程序需要的同版 SDK 和 core
(
  source "$WAZERO/.github/scripts/upstream/setup.sh"
  install_moonbit wasm,wasm-gc
  bash collect.sh "$work/inputs" "$work/new-run"
)
python3 -B verify.py "$work/new-run/records"
```

[原程序脚本](https://github.com/xowenx/wazero/blob/e57fba1f30bdd73a299be22877d42fa3d65868bd/.github/scripts/upstream/programs.sh)锁定 [moonbitlang/benchmark](https://github.com/moonbitlang/benchmark/tree/6327bf882f1ca060e236727cd96b80e7f42627f2) 和 SDK。它适配旧 manifest 与 `run` 导出，保留原有断言，另用 [smoke.py](https://github.com/xowenx/wazero/blob/e57fba1f30bdd73a299be22877d42fa3d65868bd/.github/scripts/upstream/smoke.py) 缩小入口参数。复跑时使用同一哈希的源码包、锁定脚本的适配和构建步骤以及已安装的同版 SDK。上游模块不随结果重新分发。

[collect.sh](collect.sh) 需要新的工作目录名，原始 checkout 保持只读。脚本构建规则程序，创建隔离的 J、诊断版 J、wazero 宿主和附加错误探针。先保存语义及诊断，后按 [series.py](series.py) 采集计时。一次完整运行涉及两千多个新进程，单项默认 900 秒超时。运行耗时取决于机器。时延、收集次数、地址和进程时间戳不要求逐位一致。Go 模块的本地 replace 路径可能影响构建 ID，两个归档分别绑定实际二进制摘要。构建日志中的本机路径已归一化。

## 如何读记录

| 文件 | 口径 |
|---|---|
| `environment.json`、`build/`、`scan.json` | 版本、构建和静态条件。[scan.py](scan.py) 只解码锁定样本所需指令，规则模块直接读取 export 和 start 索引 |
| `preflight-v8.jsonl`、`rules-v8.jsonl`、`soli-v8.jsonl` | V8 各输入单独运行，依次对应清单、两种规则目标和有状态实例对照 |
| `full.jsonl`、`smoke.jsonl`、`rules.jsonl` | 正常调用和拒绝。规则模块另含诊断进程 |
| `dispatch.jsonl`、`full-jit.jsonl`、`refusal.jsonl` | smoke 的独立分派记录、原规模 J-C 探针及三次额外的编译拒绝记录 |
| `profile.jsonl`、`soli-repeat.jsonl` | 五次任务的 Go 堆与 RSS 快照，以及单次、二次、全新进程单次运行的状态对照 |
| `cancel.jsonl`、`cancel-check.jsonl` | 初测和四次复核。进程成功表示返回了观测，须另查 interrupted、closed、results 和 rebuilt |
| `first.jsonl.gz`、`second.jsonl.gz`、`paired.csv` | 原始配对与两轮统计。CSV 中 repeat_ns 是单次任务均值，原始行是四次总和。差值使用 J-C 减对照 |
| `large.jsonl.gz`、`large.csv` | 七个原规模程序，每个模式各三次全新进程，按次序轮换 |

[规则程序](rules/rules.mbt) 通过 `reset()`、`push(codePoint)` 和 `evaluate(n)` 接受[外部输入](rules/documents.json)。结果为最多 30 个事件的命中位图。解析错误（含重复键）返回 −1，缺少必要字段、未识别的规则或不符合约定的事件返回 −2。仅覆盖列出的规则子集。每批最后重复首个文档检查恢复。[独立 Python 模型](oracle.py) 单独求值，驱动不接收期望值。
