# wasm-go-jit

[English](README.md) · [设计说明](docs/design.md) · [同一份 Wasm 的执行对照](experiments/compare/README.md) · [Go 动态加载实测](experiments/loader/REPORT.md) · [WasmGC 解释器实测与后续计划](experiments/wasmgc/README.md)

能否让已经启动的 Go 程序接收 Wasm，把它编译为由 Go 调度、由 Go GC 管理的原生函数？

主原型把 WasmGC 函数体转换成 Go 编译器内部的有类型 IR，在宿主进程中复用内联、逃逸分析、SSA 优化、写屏障和栈图生成。原型通过外部链接器和 Go 插件注册机器码。独立的[内存加载实验](experiments/loader/)已在三份固定样例上消除两处插件依赖，尚未解决安全卸载。

**仅运行随仓库提供的可信样例。** 这些适配器只识别固定模块布局，原生代码具有宿主权限。项目未实现完整的 Wasm 校验、隔离和资源限制。

## 先看结果

| 实验 | 可以验证的结论 |
| --- | --- |
| [动态加载](experiments/loader/REPORT.md) | 关闭 CGO 的宿主可在进程内编译、加载并执行 A/B/C。[独立复跑](experiments/loader/artifacts/p7/validation/summary.txt)中，已初始化宿主加载未缓存模块的就绪中位数为 5.73–5.88 ms。注册后的映射保留到进程退出。 |
| [运行期编译](experiments/compiler/README.md) | 局部对象每次调用零堆分配。把同一对象写入模块全局后变为一次。宿主挂起旧调用，发布新版本，两次调用分别返回 42 和 43。 |
| [直接生成 SSA](experiments/ssa/README.md) | 查看 Go 编译器插入写屏障前后的 IR，以及默认抢占和关闭异步抢占的差异。 |
| [影子栈](experiments/shadow-stack/README.md) | 用 Go 指针槽保存引用。只保留整数索引的反例说明索引本身无法维持对象存活。 |
| [调度边界](experiments/syscall/README.md) | 分开测量长循环中的定时器、GC、取消行为以及频繁跨边界调用的成本。 |
| [同输入对照](experiments/compare/README.md) | 让 wazero 和 Go 编译器插件执行完全相同的 67 字节整数循环，分开测量首次返回和重复调用。 |

同一个宿主还连续编译了 256 个变体。每个 Go 包归档都和独立编译的结果逐字节相同。这个检查针对编译器状态隔离。真正完成链接、执行和 V8 语义对照的 WasmGC 模块是 A、B、C 三个。

## 运行

```sh
make check         # 离线复核原有五组实验
make test          # 另做 Go 测试、编译和静态检查
make compiler      # 复跑进程内编译、版本切换和 256 次产物对比
make compare       # 复跑与 wazero 的同输入对照
make ssa
make shadow-stack
make syscall
make reproduce     # 串行运行原有五组实验
make loader-check  # 离线复核加载实验、三轮历史计时与发布验证
make loader        # 在隔离目录运行一轮 P0–P7，包含社区对照
```

离线复核只需要 Python 3.9+ 和 make。[加载实验](experiments/loader/repro/README.md)另需联网、strace、Node.js 24+ 和可执行的临时目录。原有实验完整复跑需要 Linux/amd64、带源码的 Go 1.27.5、GCC、CGO、Python 3、GNU sed 和 timeout。V8 对照建议安装 Node.js 24 以上版本。首次运行可能下载 go.mod 中固定的依赖，并构建 Go 编译器。脚本通过临时 overlay 或临时依赖副本工作，不改动 Go 安装。

## 对 wazero 的意义

在 67 字节整数模块上，wazero 首次返回约 0.48 毫秒，Go 插件路径约 229 毫秒，单独链接约 206 毫秒。重复的一步计算通过强类型 Go 函数调用只需约 3 纳秒，wazero 的 CallWithStack 约 29 纳秒。两种接口承担的工作不同。每次循环一百万步时，耗时范围重叠。

这组数据支持继续探索可选后端。要讨论替换现有后端，还需要覆盖通用校验、内存边界、取消、可移植性和卸载，并在真实应用上验证收益。Gollvm 和 TinyGo 都把 Go 程序接到 LLVM 上。这里选择从 Wasm 接入标准 Go 编译器，目的是复用 Go 的运行时协作机制。
