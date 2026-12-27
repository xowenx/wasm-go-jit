(module $demo/limit@0.1.0
 (type $0 (array (mut i32)))
 (type $1 (struct (field (ref $0))))
 (type $2 (func (param i32) (result i32)))
 (type $3 (func (param i32 i32) (result i32)))
 (type $4 (func (param i32 i32 i32) (result i32)))
 (type $5 (func))
 (global $global$0 (mut (ref null $1)) (ref.null none))
 (memory $0 1)
 (export "work" (func $0))
 (export "used" (func $1))
 (export "reserve" (func $2))
 (export "trap_access" (func $3))
 (start $4)
 (func $0 (type $3) (param $0 i32) (param $1 i32) (result i32)
  (local $2 i32)
  (local $3 i32)
  (local $scratch i32)
  (local.set $3
   (local.get $1)
  )
  (local.set $scratch
   (i32.const 0)
  )
  (loop $label0
   (block $label1
    (local.set $scratch
     (block $label (result i32)
      (if
       (i32.lt_s
        (local.tee $2
         (local.get $scratch)
        )
        (local.get $0)
       )
       (then
        (local.set $3
         (i32.add
          (i32.mul
           (local.get $3)
           (i32.const 1664525)
          )
          (i32.const 1013904223)
         )
        )
        (br $label
         (i32.add
          (local.get $2)
          (i32.const 1)
         )
        )
       )
      )
      (br $label1)
     )
    )
    (br $label0)
   )
  )
  (local.get $3)
 )
 (func $1 (type $2) (param $0 i32) (result i32)
  (if
   (if (result i32)
    (i32.lt_s
     (local.get $0)
     (i32.const 0)
    )
    (then
     (i32.const 1)
    )
    (else
     (i32.ge_s
      (local.get $0)
      (array.len
       (struct.get $1 0
        (ref.as_non_null
         (global.get $global$0)
        )
       )
      )
     )
    )
   )
   (then
    (return
     (i32.const -2)
    )
   )
  )
  (array.get $0
   (struct.get $1 0
    (ref.as_non_null
     (global.get $global$0)
    )
   )
   (local.get $0)
  )
 )
 (func $2 (type $4) (param $0 i32) (param $1 i32) (param $2 i32) (result i32)
  (local $3 i32)
  (if
   (if (result i32)
    (i32.lt_s
     (local.get $0)
     (i32.const 0)
    )
    (then
     (i32.const 1)
    )
    (else
     (if (result i32)
      (i32.ge_s
       (local.get $0)
       (array.len
        (struct.get $1 0
         (ref.as_non_null
          (global.get $global$0)
         )
        )
       )
      )
      (then
       (i32.const 1)
      )
      (else
       (if (result i32)
        (i32.le_s
         (local.get $1)
         (i32.const 0)
        )
        (then
         (i32.const 1)
        )
        (else
         (i32.lt_s
          (local.get $2)
          (i32.const 0)
         )
        )
       )
      )
     )
    )
   )
   (then
    (return
     (i32.const -2)
    )
   )
  )
  (if
   (if (result i32)
    (i32.gt_s
     (local.tee $3
      (array.get $0
       (struct.get $1 0
        (ref.as_non_null
         (global.get $global$0)
        )
       )
       (local.get $0)
      )
     )
     (local.get $2)
    )
    (then
     (i32.const 1)
    )
    (else
     (i32.gt_s
      (local.get $1)
      (i32.sub
       (local.get $2)
       (local.get $3)
      )
     )
    )
   )
   (then
    (return
     (i32.const -1)
    )
   )
  )
  (array.set $0
   (struct.get $1 0
    (ref.as_non_null
     (global.get $global$0)
    )
   )
   (local.get $0)
   (i32.add
    (local.get $3)
    (local.get $1)
   )
  )
  (array.get $0
   (struct.get $1 0
    (ref.as_non_null
     (global.get $global$0)
    )
   )
   (local.get $0)
  )
 )
 (func $3 (type $2) (param $0 i32) (result i32)
  (array.get $0
   (struct.get $1 0
    (ref.as_non_null
     (global.get $global$0)
    )
   )
   (local.get $0)
  )
 )
 (func $4 (type $5)
  (global.set $global$0
   (struct.new $1
    (array.new $0
     (i32.const 0)
     (i32.const 32)
    )
   )
  )
 )
 ;; custom section "producers", size 61
)
