# P22 初查 · 一个引用字段跨过 host 回调时，谁在保活？

2026-12-27 UTC。以下是对固定版本源码、Wasm 字节和已有运行记录的交叉核对。尚未修改 Wazevo，也未重新计时。[返回研究问题](README.md)

## 对齐同一个输入

[原件](../../shadow-stack/nodes.wasm)为 247 B。函数 `probe` 创建值为 17 和 25 的两个对象，把第二个对象写回第一个对象的字段，形成环。清掉一个 local 后，程序经 `phase` 回调和 `burn` 循环再读取另一个对象。正常路径返回 42，trap 路径在第一次回调前执行 `unreachable`。见 [WAT](../../shadow-stack/nodes.wat#L12-L37)。

[P20 诊断](../lab/records/final/p20/comparison.csv#L113-L115)中 J-C 与 L-C 的原始输入摘要相同，两者各通过 522 条模型动作。J-C 直接接收原件，L-C 将原件翻译为 [467 B 普通 Wasm](../lab/records/final/p18/products/nodes.wasm)再交给 Wazevo。P15-J 和 P19 的生命周期探针各有自己的调用序列，不能用 P20 的动作数作它们的分母。

## 两次取值和一次字段更新

按 [P18 源映射](../lab/records/final/p18/products/nodes.json#L339-L359)逐字节核对。下表的半开区间是各自 Wasm 文件的十进制偏移，字节为十六进制。两列都指向 Wasm 字节码。

| 原件区间与字节 | lowering 后区间与字节 | 产生的私有调用 |
|---|---|---|
| `[155,157) 20 02` | `[303,310) 20 02 41 9b 01 10 03` | `copy(a)` |
| `[157,159) 20 03` | `[310,317) 20 03 41 9d 01 10 03` | `copy(b)` |
| `[159,163) fb 05 00 01` | `[317,322) 41 9f 01 10 04` | `set_0_1` |

[绑定表](../lab/records/final/p18/products/nodes.json#L12-L57)中函数索引 3 是 `copy`，4 是 `set_0_1`。每条私有调用还传入原始偏移。当前 [lowering](../lab/front/emit.go#L190-L227) 为两次 `local.get` 各创建一份独立所有权。[Go helper](../lab/roots/roots.go#L149-L192) 在 `set` 时消费两个临时编号，更新 `Links[1]`，保留两份 local 的原始编号。

这段直线代码生成了三个 helper 调用点。其中两次用于临时引用复制。尚未测得这三次调用分别耗时多少，也没有证据表明它们可以解释 P21 的总时间差。

## 可迁移的设计与 ABI 边界

**J-C 的强引用。** [锁定提交](../direct/records/build/module.info#L1-L8)的 [Ref](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/ref.go#L6-L15) 含 `unsafe.Pointer` 和 payload。[exec 分配引用槽](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L210-L241)，[进入机器码](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1260-L1288)时传入 `R` 与边界，[退出处理](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1485-L1497)从 `x.rchunks` 恢复 `[]Ref` 视图。GC 可见性依赖仍可达的类型化存储。传给机器码的 `uintptr` 本身不能保活对象。

**J-C 的写屏障。** 在 amd64 baseline JIT 上，已有对象的 [struct.set 引用分支](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/gc.go#L125-L141) 经过 [refCopy → refPut → ptrPut](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs_amd64.go#L54-L106)。[开关地址](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/barrier.go#L7-L22)来自 `runtime.writeBarrier`，由[引擎选定](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L266-L281)。指针写入在屏障开启时可经[保存寄存器的路径](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/refs_amd64.go#L137-L162)和 [amd64 汇编桥](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/entry_amd64.s#L38-L55) 到达 [storeRefGo](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/ssacode.go#L619-L630)。最终赋值 `*slot = p` 由构建宿主时的 Go 编译器处理。[新对象初始化](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/gc.go#L254-L303)有不同前提。源码能说明实现路径，现有计数不能证明这次字段更新恰逢并发标记。

**为什么不能直接搬汇编桥。** J-C 的[执行约定](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/jit/README.md#L10-L18)要求生成代码不移动硬件 SP，见 [enterRaw](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/entry_amd64.s#L13-L18)。[官方 wazero v1.12.0](../smoke/records/build/origin-github.com-tetratelabs-wazero.log#L1-L15) 的 [callEngine](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L21-L33) 持有 `[]byte` 栈，[amd64 入口](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/backend/isa/amd64/abi_entry_preamble.go#L48-L58) 保存原 RSP、RBP 并换栈。向字节栈写入地址不会让它成为 Go 的指针槽。当前 L-C 沿 [GoModuleFunction 退出与恢复](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L415-L428)进入[适配器](../lab/host/lower/provider.go.txt#L172-L196)，由 [Go 指针字段和 map](../lab/roots/roots.go#L14-L35) 保活。可以优先评估分离根存储的思路，直接跳转到 J-C 的写屏障桥缺少相同的栈前提。

## 已有运行证据

| 观察位置 | J-C 的 active slots | L-C 的临时 Handle |
|---|---:|---:|
| 首次成功调用，phase 1–4 | 每次 2 | 每次 1 |
| phase 5–6，两个 local 都已置空 | 每次 1 | 每次 0 |
| 返回宿主完成清理后 | 0 | 0 |

数字来自 [J-C 根快照](../direct/records/details.csv#L182-L193)、[原生入口与恢复计数](../direct/records/dispatch.csv#L564-L575)、[L-C 第 24 条事件](../lab/records/final/p19/events.jsonl#L24)和[检查逻辑](../lab/host/lower/lifetime.go.txt#L95-L117)。两列单位不同，均不能当作活对象数。J-C 首次正常退出时仍有一个底层指针槽，随后两次强制 GC 记录到的有效弱引用数依次为 2、0。这说明逻辑释放与物理清理需要分别验证。

## 还需回答什么

- 若借用两个 local 的引用，只在一个 Go helper 内更新字段，能否保留别名、空引用 trap、原始报错偏移、重入和清理语义？能否复用 [P19 的故意漏根对照](../lab/records/final/p19/roots.csv#L25-L30) 检验它？只对该夹具打补丁无法回答这个问题。
- J-C 的 [ExitPoll](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/jit_on.go#L1376-L1383) 会调用 [pollContext](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/wasm/internal/engine/exec.go#L450-L459)。Wazevo 在开启终止检查时有[入口检查](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/call_engine.go#L253-L264)和[循环头检查](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/frontend/lower.go#L1353-L1366)。减少 host 调用会不会同时减少进入 Go 的机会？[首轮调度记录](../lab/records/final/schedule/summary.csv#L18-L29)只覆盖已测路径。
- 代码仍在执行或等待回调恢复时，谁保证其有效？从 J-C 的 [进入与释放](https://github.com/go-quickjs/go-quickjs/blob/2bbdfa8fe13f3dbfcb69ee0fd525e337501bf454/internal/jit/raw.go#L116-L134)、Wazevo 的 [executablesFinalizer](https://github.com/wazero/wazero/blob/2ab480b55fa408d6b35df97fe32a60d08bd6e201/internal/engine/wazevo/engine.go#L919-L932) 和[驻留观测](../residency/README.md#L30-L45)继续查证。对象可回收、机器码可复用、映射解除和 RSS 下降需要不同证据。
