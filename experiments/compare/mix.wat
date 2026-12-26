(module
  (func (export "mix") (param $x i32) (param $n i32) (result i32)
    ;; Run at least once. The harness uses positive counts.
    (loop $again
      (local.set $x
        (i32.add (i32.mul (local.get $x) (i32.const 1664525))
                 (i32.const 1013904223)))
      (br_if $again (local.tee $n (i32.sub (local.get $n) (i32.const 1)))))
    (local.get $x)))
