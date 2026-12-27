(module
  (type (func (param i32) (result i32)))
  (import "env" "add" (func (type 0)))
  (func (export "f") (type 0)
    local.get 0
    call 0))
