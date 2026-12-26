(module
 (type $0 (func (param i32 i32) (result i32)))
 (type $1 (func (param i32)))
 (type $2 (func (param i32) (result i32)))
 (type $3 (func (param i32 i32)))
 (import "env" "phase" (func $fimport$0 (type $1) (param i32)))
 (import "heap" "new" (func $fimport$1 (type $0) (param i32 i32) (result i32)))
 (import "heap" "link" (func $fimport$2 (type $3) (param i32 i32)))
 (import "heap" "value" (func $fimport$3 (type $2) (param i32) (result i32)))
 (import "heap" "next" (func $fimport$4 (type $2) (param i32) (result i32)))
 (import "heap" "put" (func $fimport$5 (type $0) (param i32 i32) (result i32)))
 (global $global$0 (mut i32) (i32.const 123))
 (export "hash" (global $global$0))
 (export "probe" (func $1))
 (func $0 (type $1) (param $0 i32)
  (local $1 i32)
  (local.set $1
   (global.get $global$0)
  )
  (loop $label
   (local.set $1
    (i32.add
     (i32.mul
      (local.get $1)
      (i32.const 1664525)
     )
     (i32.const 1013904223)
    )
   )
   (br_if $label
    (local.tee $0
     (i32.sub
      (local.get $0)
      (i32.const 1)
     )
    )
   )
  )
  (global.set $global$0
   (local.get $1)
  )
 )
 (func $1 (type $0) (param $0 i32) (param $1 i32) (result i32)
  (local $2 i32)
  (local $3 i32)
  (local $4 i32)
  (if
   (i32.le_s
    (local.get $0)
    (i32.const 0)
   )
   (then
    (unreachable)
   )
  )
  (local.set $2
   (call $fimport$5
    (call $fimport$1
     (i32.const 17)
     (i32.const 0)
    )
    (i32.const 1)
   )
  )
  (local.set $3
   (call $fimport$5
    (call $fimport$1
     (i32.const 25)
     (local.get $2)
    )
    (i32.const 2)
   )
  )
  (call $fimport$2
   (local.get $2)
   (local.get $3)
  )
  (if
   (local.get $1)
   (then
    (unreachable)
   )
  )
  (local.set $3
   (call $fimport$5
    (i32.const 0)
    (i32.const 2)
   )
  )
  (call $fimport$0
   (i32.const 1)
  )
  (call $0
   (local.get $0)
  )
  (call $fimport$0
   (i32.const 2)
  )
  (local.set $3
   (call $fimport$5
    (call $fimport$4
     (local.get $2)
    )
    (i32.const 2)
   )
  )
  (local.set $2
   (call $fimport$5
    (i32.const 0)
    (i32.const 1)
   )
  )
  (call $fimport$0
   (i32.const 3)
  )
  (call $0
   (local.get $0)
  )
  (call $fimport$0
   (i32.const 4)
  )
  (local.set $4
   (i32.add
    (call $fimport$3
     (local.get $3)
    )
    (call $fimport$3
     (call $fimport$4
      (local.get $3)
     )
    )
   )
  )
  (local.set $3
   (call $fimport$5
    (i32.const 0)
    (i32.const 2)
   )
  )
  (call $fimport$0
   (i32.const 5)
  )
  (call $0
   (local.get $0)
  )
  (call $fimport$0
   (i32.const 6)
  )
  (local.get $4)
 )
)
