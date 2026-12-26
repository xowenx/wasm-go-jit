# 在运行中的 Go 宿主里复用 Go 编译器处理 WasmGC

这个实验问了两个不同的问题。能否把 Go 的内联、逃逸分析和后端拿来，在宿主启动后编译 WasmGC？能否在同一个宿主进程里反复调用这套编译器？

对随包的三个小模块，两件事都做到了。编译器既可以独立运行，也可以作为插件进入普通 Go 宿主。两条路径都使用标准 Go 链接器和系统链接工具生成动态库，执行前经 `plugin.Open` 注册。这仍有磁盘 I/O 和外部链接过程。

## 如何查看证据

在解压目录执行 `python3 report.py artifacts` 即可复核已保存的日志，无须 Go 工具链。归档日志中临时生成的 guest.go 路径已经简化，数值保持原样。可直接阅读 [测量汇总](artifacts/summary.txt)、[进程内运行日志](artifacts/inproc.log) 和 [256 次连续编译](artifacts/sweep.log)。

| 关心的问题 | 源码或证据 |
| --- | --- |
| Wasm 如何变成 Go 的有类型 IR | [frontend.go.txt](frontend.go.txt) 的 wasmIR 和 wasmFunction |
| 怎样在原版编译器中插入前端 | [overlay.py](overlay.py) |
| 怎样在一个进程中再次调用 Go 编译器 | [compiler_plugin.go.txt](compiler_plugin.go.txt) 的 Compile |
| 哪些部分由固定 Go 声明提供 | [guest.go.txt](guest.go.txt) |
| 何时调用编译器、链接器和 plugin.Open | [host/main.go](host/main.go) 的 load |
| 关闭内联后，指针是否放在栈上 | [A 的汇编](artifacts/noinline/A.log) 中 Eval 的 LEAQ 和 Consume 调用 |
| 哪一步生成了堆分配和写屏障 | [B 的汇编](artifacts/B.log) 中 Eval 的 mallocgc 和 gcWriteBarrier |
| 只靠 linkname 能否找到编译器 | [符号表](artifacts/symbols.log) 和 [链接结果](artifacts/linkname.log) |
| 进程内编译和独立进程的结果是否一致 | [compare.py](compare.py)、[对比结果](artifacts/compare.log)、[sweep/main.go](sweep/main.go) |
| 用标准 WasmGC 引擎核对结果 | [control.mjs](control.mjs) 和 [Node.js/V8 日志](artifacts/v8.log) |

## 从 Wasm 到机器码

```text
Wasm 二进制的 code 段
    ↓
noder 的 syntheticBody 回调 → cmd/compile/internal/ir
    ↓
内联、逃逸分析、walk、SSA、写屏障、寄存器分配和栈图
    ↓
Go 包归档 .a
    ↓
cmd/link 和外部链接工具 → .so
    ↓
plugin.Open → Lookup("NewGuest") → 新实例
```

所有模块使用同一份 Go 声明。它提供 Cell、Instance、参数和返回值、实例工厂以及空引用陷阱。三个占位函数体故意 panic。适配器从 Wasm 二进制读取指令，把 struct.new 降为有类型的 ir.ONEW，把 global.set 降为对 Instance.Held 的指针赋值，把 Wasm 的直接函数调用保留为 IR 调用。它没有手写堆栈分配决定，也没有手写写屏障。模板中给 Eval 和 Read 标了 noinline，便于按函数检查汇编。Consume 允许正常内联。

接入点影响正确性。Go 1.27.5 的内联器会重新从 Unified IR 获取函数体。开发时只替换 fn.Body，内联器会再次读到占位的 panic。最终实现给这三个函数安装了相同的 synthetic 回调，编译和内联时都从 Wasm 构造新 IR。实验只生成单包 main。跨包复用还要解决向其他编译单元导出真实内联体的问题。

## 三个可执行的对照

模块定义的 Cell 只有一个 i32 字段。eval 收到 17 后创建 Cell，跨过一次导入的 pause 调用，再经 consume 取值相加。read 在尚无全局对象时应触发空引用陷阱。

| 模块 | 和上一个版本的区别 | eval(17) | 每次 eval 的 Go 堆分配 | 强制 GC 后 read() |
| --- | --- | ---: | ---: | --- |
| [A](fixtures/A.wat) | 只保留局部引用 | 42 | 0 | 空引用陷阱 |
| [B](fixtures/B.wat) | 增加 global.set，保存同一个对象 | 42 | 1 | 17 |
| [C](fixtures/C.wat) | 常量由 25 变为 26 | 43 | 1 | 17 |

分配用 testing.AllocsPerRun(10000, ...) 测量，仅覆盖已实例化模块的正常 eval 调用。打开和关闭内联两组均有相同的分配结果。正常优化可能将对象消去。关闭内联后 A 的汇编能看到取栈上地址传给 Consume。B 的 Eval 含条件写屏障路径，是否实际走慢路径取决于 GC 阶段。实例工厂本身含有其他分配和写屏障，因此报告只查 Eval 段。

在 B 的导入回调中暂停一个尚未返回的调用，宿主强制 GC，编译并发布 C，执行新调用并再次 GC。旧调用恢复后返回 42，新调用返回 43。两份实例的全局变量保持独立。切换的是后续调用所取的函数入口，无须更改正在执行的栈帧。最后切回 A 命中进程内代码缓存。这个测试没有把旧实例的状态迁移到新版本。

## 反复调用编译器

通过 go build -overlay 从原有 GOROOT 构建两种工具，不修改已安装的 Go 源码。

- 独立编译器路径为每个新模块启动一次定制的 cmd/compile。运行时不调用 go build 重新构建整个宿主。
- 进程内路径把定制的 cmd/compile 构建为 ircompile.so。宿主读取其 Compile 函数，在宿主进程里直接调用 gc.Main(amd64.Init)。这里的 gc 是 Go compiler 的包名。

编译器使用进程级状态。开发中只重设标准 flag 集时，第二次调用在 typecheck.InitRuntime 遇到了已有符号。重新初始化包表后还要处理类型符号、反射队列、函数体读取器和静态临时变量计数器。只检查返回值会漏掉残留的类型描述或符号编号变化。

最终实验对 A、B、C 生成的 .a 与各自独立编译结果逐字节比对。此外，在同一个新宿主里连续编译 256 个不同模块，交替使用 A、B 两种对象生命周期，并遍历单字节有符号 LEB128 的 128 个值。全部 .a 与独立进程的结果逐字节一致。两路复用同一份 Wasm 前端，故此项验证针对前次编译留下的状态。只有 A、B、C 进行了链接、实际调用和 V8 语义对照。每轮使用临时目录，源路径会影响归档中的调试信息，跨目录运行不要求哈希相同。

## 计时

Linux amd64，Go 1.27.5，CGO_ENABLED=1。每种方式启动 7 个宿主，每个宿主首次编译和加载 A、B、C 各一次。下表是每种方式 21 次的中位数，单位为毫秒。最后一列先对每次样本的三个阶段求和，再取中位数。

| 编译方式 | 编译 | 链接 | 打开和查找入口 | 三阶段总计 |
| --- | ---: | ---: | ---: | ---: |
| 独立编译进程 | 12.651 | 200.057 | 1.673 | 215.445 |
| 进程内编译器插件 | 6.358 | 189.831 | 3.884 | 199.732 |

进程内模式首次加载编译器插件的中位耗时另为 11.580 毫秒。计时包含各阶段相应的工具启动和文件操作，排除了宿主、编译器及依赖包的预先构建、输入文件准备和测试调用。计时批次关闭了 -S、-m 和 SSA 诊断，保留三条简短的前端记录。插件链接使用 -w。已有 Go 构建缓存和系统文件缓存。链接占进程内路径全部计时样本三个阶段总和的 95.3%。样例只有 121 或 125 字节。这些数值有明显的固定开销，不能推广到大型模块，亦不代表函数执行吞吐量。

从压缩包解出干净副本后又进行了一轮[独立复测](artifacts/recheck.txt)。进程内路径的编译、链接和打开三个阶段中位数分别为 8.122、260.749 和 5.334 毫秒。链接在本轮占 94.6%。两次测量有波动，适合比较阶段占比，不宜把个别耗时作为稳定性能指标。

## 复跑

需要带源码的 Go 1.27.5、Linux amd64、GCC、Python 3、允许执行的临时目录以及可选的 Node.js 24 以上版本。已包含二进制 Wasm 样例。无需安装第三方 Go 依赖。首次编译 Go 编译器及其插件版本会比较慢。

```sh
python3 report.py artifacts
sh run.sh
python3 report.py replay
```

如要核对从 WAT 的转换，原始文件使用 MoonBit 工具链中的 Binaryen wasm-opt 125 生成，例如 `moon-wasm-opt --all-features fixtures/A.wat -o /tmp/A.wasm`。不同工具版本可能输出等价的不同编码。实验的输入白名单只接受随包字节。

## 适用范围

- 这是固定模块布局的研究原型，没有修改 wazero。它没有通用 Wasm 校验、资源限制、独立安全审计和完整 WasmGC 语义。只用配套可信输入。Go 插件拥有宿主进程权限。
- 编译器插件实现了串行调用和针对本样例的有限状态重置。它会修改进程参数和 flag 集，编译器内部也有退出进程的错误路径。不能据此推断可重入、并发安全、无内存泄漏或适用于其他 Go 版本。独立进程便于隔离这类状态与错误。
- Go 插件要求宿主和插件的共同依赖具有兼容的构建指纹。这里对编译器插件设置 -pgo=off 以匹配宿主，且固定了工具链和构建环境。进程内缓存只在上述环境不变时使用模块内容哈希。持久化缓存还需要工具链构建标识、目标、选项、适配器及宿主 ABI 的信息。
- 标准 plugin 没有卸载接口。切换入口释放不了旧动态库。要消除外部链接，仍需处理目标文件重定位、类型及符号解析、函数和栈图注册、并发发布与代码生命周期。目前实验没有实现纯内存链接器。
- 这个前端只给能看见的指针流提供精确信息。若跨宿主边界的调用能留下引用，或者运行期的函数表目标未知，编译器可能保守地安排堆分配。通用实现还需要维持 Wasm 类型和引用身份。

## 对照源码

[Go 编译阶段](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/gc/main.go#L218-L296) · [逃逸分析](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/escape/escape.go#L18-L46) · [Unified IR 内联](https://github.com/golang/go/blob/go1.27.5/src/cmd/compile/internal/noder/reader.go#L3702-L3820) · [插件外部链接](https://github.com/golang/go/blob/go1.27.5/src/cmd/link/internal/ld/config.go#L143-L164) · [插件初始化](https://github.com/golang/go/blob/go1.27.5/src/runtime/plugin.go#L13-L80) · [Go plugin 文档](https://pkg.go.dev/plugin)
