# 用 Go GC 管理 Wasm 对象和影子栈

这个最小实验让 Go 负责追踪并回收两个有环的对象，让 wazero 的原生编译器执行整数计算。主程序仅使用 Go 实现，CGO_ENABLED=0。所用环境为 Linux amd64、Go 1.27.5、Node.js 24.22.3。Go 依赖通过 go.mod 的 replace 固定至 [wazero PR #2533](https://github.com/wazero/wazero/pull/2533) 的 bd5e8c576760 版本，以便机器码运行时调度器可以收回 P。该分支本身不会自动实现 WasmGC。

## 运行

已有编译产物。在本目录运行 `CGO_ENABLED=0 go run .` 即可观察 Go 端结果。第一次会下载 Go 依赖。可单独用 `node control.mjs` 在支持 WasmGC 的 V8 里运行原始模块。

`sh verify.sh` 需要 Python 3 和 Go。脚本重新生成并比对转换后的文件，执行主演示、Go 静态检查和强制并发回收测试。若已安装 Node，则也会运行 V8 对照。另可运行 `CGO_ENABLED=1 go test -race -v -count=1 .` 检查 Go 辅助代码，竞态检测器不覆盖动态生成的机器码。

## 模块与实现

1. 原始 nodes.wat 定义带整数值和可空 next 字段的递归结构类型，用 WasmGC 指令创建 A 和 B，连接 A → B → A。nodes.wasm 是原始二进制文件。V8 上返回 17 + 25 = 42，三次整数循环产生校验值 1588070907。
2. lower.py 只接收本样例的二进制布局，将 struct.new、struct.get、struct.set、空引用与局部引用赋值转换为普通 Wasm 和 Go 导入函数。整数循环的函数体原样保留。lowered.wat 是转换结果的反汇编。这个小工具依赖已知的类型段与表达式形状，没有实现通用的 WasmGC 校验和类型系统。只适用于随包样例。
3. heap.go 把两个对象分配在 Go 堆上。frame.slots 是固定大小的影子栈。0 表示空，1 和 2 对应源程序的 A、B 局部变量，3 是表达式临时槽。此样例同时至多有一个活跃引用临时值。机器码只处理索引。槽位和 next 字段是普通 Go 指针，由 Go 辅助函数完成引用写入。results/barriers.txt 记录了这次构建中写屏障相关的反汇编。
4. main.go 为一次执行保留根帧，返回或 trap 时都会清空槽位。Wasm 在六个观测点中间执行三段纯机器码。另一个 goroutine 在每段期间请求两次 GC，用 weak.Pointer 观察两个对象。GC 前后均采样 Go 调用栈，检查是否能看到处于 syscall 状态的 wazero 恢复入口。采样结果可能随平台、编译器和调度时机变化。若 native-at-both-samples 为 false，不能据此认定该轮 GC 发生在原生循环内部。

## 预期观测

| 当前强引用 | 对 A 和 B 的弱引用 |
| --- | --- |
| 只保留 A | 都有效 |
| 从 A.next 取到 B，只保留 B | 都有效 |
| 无根，A 与 B 仍然互指 | 都失效 |
| 反例，故意清空槽位，仅保留 Wasm 整数索引 | 都失效 |

反例在下一次读取对象之前主动终止。全程没有把整数转换回裸地址。弱引用失效反映的是 Go 收集器对对象可达性的判断，不等于内存已返还操作系统。Go 不保证弱引用在固定轮数后失效。

results/ 下有 V8、Go 默认配置、额外标记校验和压力测试记录。stress_test.go 在同一实例连续执行 5000 次，同时另一 goroutine 请求 GC，检查对象环和槽位清理。主动回收次数随系统负载变化。

## 实验边界

演示仅覆盖一个类型、一层调用帧、一个实例内的串行访问和无返回引用的函数。可重入调用、多帧、跨实例、全局、表、宿主长期持有和其他引用来源都要扩展根管理。本实验没有测量逐次跨越 Go 边界的性能。代码用于研究，不能作为处理任意外部模块的 WasmGC 实现。

[Go 的混合写屏障](https://github.com/golang/go/blob/go1.27.5/src/runtime/mbarrier.go#L24-L61) · [每个 P 的写屏障缓冲](https://github.com/golang/go/blob/go1.27.5/src/runtime/mwbbuf.go#L5-L43) · [wazero 对引用栈的讨论](https://github.com/wazero/wazero/issues/2426#issuecomment-4799292515)
