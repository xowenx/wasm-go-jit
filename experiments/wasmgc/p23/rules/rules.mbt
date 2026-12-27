///|
priv enum Rule {
  All(Array[Rule])
  Any(Array[Rule])
  Neg(Rule)
  Equals(String, Json)
  AtLeast(String, Double)
  Invalid
}

///|
fn decode(value : Json) -> Rule {
  guard value is Object(obj) else { return Invalid }
  if obj.get("all") is Some(Array(xs)) {
    return All(xs.map(decode))
  }
  if obj.get("any") is Some(Array(xs)) {
    return Any(xs.map(decode))
  }
  if obj.get("not") is Some(child) {
    return Neg(decode(child))
  }
  guard obj.get("field") is Some(String(key)) else { return Invalid }
  if obj.get("eq") is Some(v) {
    return Equals(key, v)
  }
  if obj.get("gte") is Some(Number(n, ..)) {
    return AtLeast(key, n)
  }
  Invalid
}

///|
fn valid(rule : Rule) -> Bool {
  match rule {
    All(xs) | Any(xs) => xs.all(valid)
    Neg(x) => valid(x)
    Invalid => false
    _ => true
  }
}

///|
fn accept(rule : Rule, event : Map[String, Json]) -> Bool {
  match rule {
    All(xs) => xs.all(x => accept(x, event))
    Any(xs) => xs.any(x => accept(x, event))
    Neg(x) => !accept(x, event)
    Equals(key, expected) => event.get(key) == Some(expected)
    AtLeast(key, n) =>
      match event.get(key) {
        Some(Number(v, ..)) => v >= n
        _ => false
      }
    Invalid => false
  }
}

///|
fn run_doc(text : String) -> Int32 {
  let doc = @json.parse(text[:], reject_duplicate_keys=true) catch {
    _ => return -1
  }
  guard doc is Object(obj) else { return -2 }
  guard obj.get("rule") is Some(raw) else { return -2 }
  guard obj.get("events") is Some(Array(events)) else { return -2 }
  let rule = decode(raw)
  if !valid(rule) || events.length() > 30 {
    return -2
  }
  let mut mask = 0
  for i, value in events {
    guard value is Object(event) else { return -2 }
    if accept(rule, event) {
      mask = mask | (1 << i)
    }
  }
  mask
}

///|
let buffer : StringBuilder = StringBuilder()

///|
#export_name("reset")
pub fn reset() -> Unit {
  buffer.reset()
}

///|
#export_name("push")
pub fn push(code : Int32) -> Unit {
  if code.to_char() is Some(c) {
    buffer.write_char(c)
  }
}

///|
#export_name("evaluate")
pub fn evaluate(repetitions : Int32) -> Int32 {
  let text = buffer.to_string()
  let mut result = 0
  for i = 0; i < repetitions; i = i + 1 {
    result = run_doc(text)
  }
  result
}
