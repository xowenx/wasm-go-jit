"""In the bundled sample, change only the second node's i32.const from 25 to 26."""
import pathlib,sys
blob=pathlib.Path('nodes.wasm').read_bytes()
p=bytes.fromhex('41192002fb0000')
assert blob.count(p)==1
out=blob.replace(p,bytes.fromhex('411a2002fb0000'))
assert sum(a!=b for a,b in zip(blob,out))==1
pathlib.Path(sys.argv[1]).write_bytes(out)
