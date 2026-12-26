# 让 Go 知道 wazero 正在执行外部机器码

本实验只讨论执行边界。Linux amd64，Go 1.27.5，CGO_ENABLED=0，MoonBit 普通 Wasm 后端，不使用 WasmGC。测试进程可用约 4 核的 CPU 配额。

## 查看和复跑

- `results/summary.txt` 是汇总。执行 `python3 summary.py` 可从随包的原始数据重新计算。
- `sh run.sh` 重新编译四个二进制并跑六组测试。默认使用本机 Go 工具链，建议 Go 1.27.5，另需 GNU sed、timeout 和 Python 3。首次运行通过 Go 模块代理下载依赖。脚本使用临时目录内的依赖副本打补丁，结束后清理。复跑结果进入 `rerun/`。
- `wasm/limit.wasm` 与上一轮的额度模块相同。work 仅做 1.2 亿次整数乘加，used 是一个读账户额度的短函数。已附源代码和编译产物。整个循环没有分配、宿主调用或 I/O。
- `wasm/bounce.wat` 和对应二进制用于附加对照。先验证 trap，然后从 Wasm 两次调用 Go，在回调中主动进行调度和 GC，中间触发 memory.grow，返回值为 42。这个测试不覆盖所有跨语言交互。

## 六组构建

| 名称 | 修改 | WithCloseOnContextDone |
| --- | --- | --- |
| stable-off | 原版 wazero v1.12.0 | false |
| enter | v1.12.0 的两个机器码入口加上 entersyscall 和 exitsyscall | false |
| block | 入口改用 entersyscallblock，出口不变 | false |
| pr-off | [PR 2533 的提交 bd5e8c576760](https://github.com/mpoindexter/wazero/commit/bd5e8c576760fb0ab61b51c240de981901cbfb78) | false |
| pr-on | 同一提交，启用系统调用边界以及机器码里的关闭标志检查 | true |
| stable-on | 原版 wazero v1.12.0，回到 Go 执行检查 | true |

`bracket.go.txt` 是独立的最小实验。脚本把 v1.12.0 的 call_engine.go 中首次进入机器码及宿主回调完成后恢复执行的入口都包起来。Go 的控制逻辑仍在正常 Go 环境里运行。PR 通过 go.mod 的 replace 单独固定到作者分支的提交，未与本地实验补丁混用。每组进程独立，不共享机器码缓存。

## 读表

- timer_ms 和 return_ms 在 GOMAXPROCS=1 下测量。独立 Go 定时器计划在第 5 毫秒执行，传给 Wasm 的 context 期限为 20 毫秒。前者是回调实际启动时刻，后者是调用返回时刻。closed 是实例被关闭的次数。原始文件也记录了两个 P 时的结果。超时检测不是硬实时保证。
- pause_ms 和 full_ms 来自另一批没有设置期限的完整循环。固定 GOMAXPROCS=2，在约第 5 毫秒由另一个 goroutine 主动调用 runtime.GC。每轮核对 GC 计数增加 1。pause_ms 为 runtime.MemStats.PauseTotalNs 增量，包含等待 P 停止的时间。不能据此断言所有 goroutine 在整个时间段内都静止。full_ms 是计算全部结束的时间。
- short_ns 是缓存函数对象并复用参数栈的 used 调用均摊耗时。每轮 25,000 次，跳过第一轮。开启取消检查还涉及上下文管理，因此应当比较 stable-off 和 enter 来单独估算包装成本。
- cpu/wall 固定 GOMAXPROCS=1，用四个独立模块实例同时做计算。Linux getrusage 的进程总 CPU 时间除以墙钟时间，可近似观察实际并行度，包含少量宿主开销。三轮取中位数，其余各项五轮取中位数。最慢的 stable-on 跳过了这项。

数值来自刻意构造的压力测试，受硬件、Go 版本和系统负载影响。特别是极短循环会放大每次回到 Go 的开销。实验没有证明通用于所有平台、所有信号和栈展开路径的安全性，也不曾尝试让 Go 扫描 WasmGC 引用。

## 工程边界

原型依赖未作为公共 API 提供的 runtime 符号和 Go 汇编调用约定。请勿把包装直接套在整个 Function.Call 外面。处于 syscall 状态的代码不能任意执行常规 Go 逻辑，必须让 GC 能通过正常的 Go 引用找到仍在使用的对象。真实系统还需要约束宿主回调、并发数和资源预算。

[Go 调度器](https://github.com/golang/go/blob/go1.27.5/src/runtime/proc.go#L4642-L4990) · [cgo 入口](https://github.com/golang/go/blob/go1.27.5/src/runtime/cgocall.go#L133-L211) · [wazero v1.12.0](https://github.com/wazero/wazero/blob/v1.12.0/internal/engine/wazevo/call_engine.go#L326-L389) · [PR 2533](https://github.com/wazero/wazero/pull/2533)
