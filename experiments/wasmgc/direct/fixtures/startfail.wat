(module
  (type $s (struct (field i32)))
  (global $g (mut (ref null $s)) (ref.null $s))
  (func $init (global.set $g (struct.new $s (i32.const 42))) unreachable)
  (start $init))
