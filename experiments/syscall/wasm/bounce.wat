(module
  (import "host" "twice" (func $twice (param i32) (result i32)))
  (memory (export "memory") 1 4)
  (func (export "bounce") (param i32) (result i32)
    (local $x i32)
    (local.set $x (call $twice (local.get 0)))
    (if (i32.eq (memory.grow (i32.const 1)) (i32.const -1)) (then unreachable))
    (call $twice (i32.add (local.get $x) (i32.const 1))))
  (func (export "trap") unreachable))
