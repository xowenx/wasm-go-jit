(module
  (type $s (struct (field i32) (field i32)))
  (func (export "one") (result i32)
    (struct.get $s 0 (struct.new $s (i32.const 42) (i32.const 17)))))
