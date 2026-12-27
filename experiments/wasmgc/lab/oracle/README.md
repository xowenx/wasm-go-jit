# P20 独立对照

在 `lab/` 下运行。输入目录包含 `cases.json` 和 [plans.py](plans.py) 列出的 16 个同名 Wasm 文件。需要 Python 3 和支持 WasmGC 的 Node.js。输出目录必须尚不存在。

```sh
python3 -B oracle/run.py "$inputs" "$out"
python3 -B oracle/test_oracle.py "$inputs"
python3 -B oracle/run.py --check "$out"
```

`inputs` 使用绝对路径。每个输入独立启动一次 Node，单进程超时 45 秒。Python 按 [model.py](model.py) 计算结果。[replay.mjs](replay.mjs) 只接收原始 Wasm 和调用的实例号、名称、参数，重新计算 SHA-256，直接实例化并执行。每组共用一个 `WebAssembly.Module`。正常用例先开两个实例，重建时丢弃实例 0 的 JS 引用并重新实例化，保留实例 1。V8 没有显式 Close，此处只验证外部状态，不推断对象已回收。失败初始化用例尝试两次，均不应产出可用实例。

## 对照范围

- MoonBit 前 1,602 条保持 [P14](../../../loader/next/p14/cases.py) 参数和顺序。对仅含 `instance/name/args` 的序列按键排序、无空白 JSON 计算摘要，防止重排。模型另算 `want`，核验原件、派生件、类型重编号的 147 次 −1、258 次 −2 和 `worksum`。乘数变体改用 16807，长度变体只允许索引 0–16。派生件的两次越界分别紧跟读写与合法数组读取。重建前后对两实例逐一读 0–31。
- 两种 nodes 编码的前 514 条都是同一实例。模型以 123 为初值，成功路径迭代 `3*n` 次，trap 不改变 hash。随后检查另一实例、非正参数、重建和恢复。每条记录包含完整 phase 和调用后的 hash。
- `dense` 按等差数列独立计算总和、分配计数及末对对象值。`objects` 记录链表长度和校验结果。`handoff` 验证别名写入和 trap 前的修改。`numeric` 覆盖带参数循环、i32 环绕、非对齐访问和内存越界。其余用例检查回调顺序、不同函数入口、重建及 start 失败。
- `test_oracle.py` 故意改错第 514 条的 hash，并在真实 V8 回放中省去 `release`。后一用例选择溢出后 `peek()` 恰为 −1 的值，用 `nullread()` 区分空根和仍存活的对象。测试输出首个分歧，序号从 1 开始。

## 记录与边界

`raw/` 保存 P14 向量、Python 版本、各组 `*.model.json` 与 `*.v8.json`。V8 原始记录包含 Node/V8 版本、实例化事件、错误原文及首个 Wasm 栈帧。实例化事件序号 0 表示首次调用前。仅识别已核对的 bounds、unreachable 和 null 三类 RuntimeError，其他错误保留并报失败。出现分歧会写入 `raw/<case>.failure.txt`，继续其余输入，最终以非零状态退出。

通过对照后发布 `<case>.json`，包含 `sha256` 和按执行顺序排列的 `calls`。每条记录都有 `instance/name/args/result/trap/phase/globals`。无返回或 trap 时 `result` 为空数组，正常时 `trap` 为空串。可见全局量为 hash 或 size，其他情况为空对象。`@rebuild` 和 `@startfail` 为宿主操作。离线 `--check` 从保存的 P14 参数重算模型，核对模型、V8 和发布文件三者的摘要字段及调用记录。要重新核验原始字节或执行 V8，需提供原输入并用新目录重跑第一条命令。
