# wasm-go-jit

[English](README.md) · [设计说明](docs/design.md) · [同一份 Wasm 的执行对照](experiments/compare/README.md) · [动态加载与 Go runtime 集成实验计划](experiments/loader/README.md)

能否让已经启动的 Go 程序接收 Wasm，把它编译为由 Go 调度、由 Go GC 管理的原生函数？

这里收集了五组可复跑的实验。主原型把 WasmGC 函数体转换成 Go 编译器内部的有类型 IR，在宿主进程中复用内联、逃逸分析、SSA 优化、写屏障和栈图生成。链接依然调用外部工具，随后通过 Go 插件机制注册机器码。

**仅运行随仓库提供的可信样例。** 这些适配器只识别固定模块布局，原生插件具有宿主权限。项目未实现完整的 Wasm 校验、隔离和资源限制。

## 先看结果

| 实验 | 可以验证的结论 |
| --- | --- |
| [运行期编译](experiments/compiler/README.md) | 局部对象每次调用零堆分配。把同一对象写入模块全局后变为一次。宿主挂起旧调用，发布新版本，两次调用分别返回 42 和 43。 |
| [直接生成 SSA](experiments/ssa/README.md) | 查看 Go 编译器插入写屏障前后的 IR，以及默认抢占和关闭异步抢占的差异。 |
| [影子栈](experiments/shadow-stack/README.md) | 用 Go 指针槽保存引用。只保留整数索引的反例说明索引本身无法维持对象存活。 |
| [调度边界](experiments/syscall/README.md) | 分开测量长循环中的定时器、GC、取消行为以及频繁跨边界调用的成本。 |
| [同输入对照](experiments/compare/README.md) | 让 wazero 和 Go 编译器插件执行完全相同的 67 字节整数循环，分开测量首次返回和重复调用。 |

同一个宿主还连续编译了 256 个变体。每个 Go 包归档都和独立编译的结果逐字节相同。这个检查针对编译器状态隔离。真正完成链接、执行和 V8 语义对照的 WasmGC 模块是 A、B、C 三个。

## 运行

```sh
make check         # 离线复核已保存的日志
make test          # 另做 Go 测试、编译和静态检查
make compiler      # 复跑进程内编译、版本切换和 256 次产物对比
make compare       # 复跑与 wazero 的同输入对照
make ssa
make shadow-stack
make syscall
make reproduce     # 串行运行全部实验
```

离线复核只需要 Python 3.9+ 和 make。完整复跑需要 Linux/amd64、带源码的 Go 1.27.5、GCC、CGO、Python 3、GNU sed 和 timeout。V8 对照建议安装 Node.js 24 以上版本。首次运行可能下载 go.mod 中固定的依赖，并构建 Go 编译器。脚本通过临时 overlay 或临时依赖副本工作，不改动 Go 安装。

## 对 wazero 的意义

这一轮中，wazero 首次返回约 0.48 毫秒，Go 插件路径约 229 毫秒，单独链接约 206 毫秒。重复的一步计算通过强类型 Go 函数调用只需约 3 纳秒，wazero 的 CallWithStack 约 29 纳秒。两种接口承担的工作不同。每次循环一百万步时，耗时范围重叠。

这组数据支持继续探索可选后端。要讨论替换现有后端，还需要覆盖通用校验、内存边界、取消、可移植性和卸载，并在真实应用上验证收益。Gollvm 和 TinyGo 都把 Go 程序接到 LLVM 上。这里选择从 Wasm 接入标准 Go 编译器，目的是复用 Go 的运行时协作机制。
