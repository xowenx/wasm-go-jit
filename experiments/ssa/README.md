# 把 WasmGC 字节码直接降到 Go 编译器 SSA

这个实验把 nodes.wasm 的两个函数体送进 Go 1.27.5 的编译器后端。目标是验证一个具体问题：当引用写入已经被表达成有 Go 指针类型的 SSA 存储，后端能否自动生成写屏障和回收、抢占所需的信息。

## 可以先看哪些文件

| 证据 | 文件 |
|---|---|
| 原始模块及可读文本 | nodes.wasm、nodes.wat |
| 读二进制、建立基本块和生成有类型 SSA | frontend.go.txt |
| Go 编译器接入点 | overlay.py |
| Go 类型、函数声明、观测回调 | guest/guest.go |
| 原生循环的两个 Phi 节点 | artifacts/Burn_01__opt.dump |
| 写屏障插入前后的 IR | artifacts/Probe_01__opt.dump、artifacts/Probe_02__writebarrier.dump |
| 寄存器分配和最终汇编 | artifacts/Probe_03__regalloc.dump、artifacts/guest-assembly.txt |
| Go 编译器生成的交互式 SSA 报告 | artifacts/Probe-SSA.html |
| GC 和异步抢占的原始观测 | artifacts/default.log、artifacts/asyncpreemptoff.log |

在浏览器里打开 Probe-SSA.html，可以展开编译阶段，点选 SSA 值查看它在不同阶段的对应关系。报告的源码栏会显示故意触发 panic 的占位体。它展示的是原始前端看到的 Go 声明，实际编译的函数体来自字节码。

## 接入位置

overlay.py 以临时文件替代本次构建所读的 cmd/compile/internal/ssagen/ssa.go，不修改本机的 Go 安装。借助 -toolexec，仅实验 guest 包使用临时编译器。Probe 和 Burn 在 Go 参数和结果的 ABI 设置完成后跳过 s.stmtList(fn.Body)，改为读取二进制的 code 段。表达式栈的元素是 *ssa.Value，局部变量映射到 Go SSA 构造器的变量。循环控制流交给原来的 insertPhis 处理，随后照常执行 ssa.Compile、寄存器分配、栈帧布局、指针活性分析及链接。

Node.Next 在后端中是 *Node。新建对象走 s.newObject，引用写入走 s.store，前端不调用 gcWriteBarrier。Watch 只记录弱引用。Instance.Layout 是零长度数组，只提供类型信息。实验没有额外的强引用表、影子栈或 entersyscall 包装。

## 原始观测

- V8、纯 Go 静态构建和动态加载的 Go 插件均得到 42。只把 Wasm 里的一个立即数从 25 改成 26，静态构建得到 43。使用原版编译器会触发 Probe 的占位 panic。
- A 和 B 互相引用。三次计算期间依次仅有 A、仅有 B、没有任何节点需要留给后续指令使用。观测到的两个弱引用分别是双活、双活、双失效。也测试了两种 unreachable 路径和后续正常调用。
- 插件测试固定 GOMAXPROCS=1。每个阶段开始时安排 5 ms 的 Go 定时器。回调先采样调用栈，再强制一次 runtime.GC，返回后再次采样。inside=true/true 表示这两次都看见 Probe 下的 Burn。每轮三个阶段，五轮共十五个窗口。默认配置下全部满足，关闭异步抢占后均不满足。表中 GC 返回时间是从阶段开始计算的墙钟时间，不是 GC 暂停时长。一个 P 上的调度和机器负载会影响结果。
- 两种执行模式的工作量不同。静态构建每段运行 5,000 万次，插件主实验每段 2.5 亿次。V8 对照分别验证了输出及对应的整数校验值。该实验不比较性能。

## 复跑

在 Linux amd64 上使用带完整源码的 Go 1.27.5 和 Python 3。在解压目录执行以下命令。

```sh
python3 report.py artifacts
sh run.sh static
sh run.sh
```

第一条只检查已有报告。第二条只做静态测试，使用 CGO_ENABLED=0。第三条还会用 CGO_ENABLED=1 构建本地可信 Go 插件，需要 C 编译工具链。结果写入 replay/。可选的 V8 对照使用 Node.js 24.22.3，执行 `node control.mjs`。没有打包预编译的原生插件。

## 边界

只处理本例的模块布局、一个固定递归类型和少量控制流形状，不具备完整的 Wasm 校验、陷阱语义、越界防护、取消或资源配额。只用于随包样例。测试回调按单实例串行运行。编译器内部接口依赖 Go 版本。本实验使用常规链接器完成函数注册，未实现通用进程内 JIT。Go 插件有受支持平台、构建一致性和不可卸载等约束。

[Go 编译流水线](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/ssagen/ssa.go#L566-L598) · [写屏障](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/ssa/writebarrier.go#L151-L171) · [安全点](https://github.com/golang/go/blob/go1.27.5/src/runtime/preempt.go#L374-L466) · [Go 插件](https://pkg.go.dev/plugin)
