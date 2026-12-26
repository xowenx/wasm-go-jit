"""Tiny, fixture-specific WasmGC to Core Wasm transformation, not a validator.
Only nodes.wasm's exact module shape and operand patterns are supported.
locals 2,3 are assigned root slots 1,2. A single scratch slot 3 is sufficient
because this particular expression tree never has two live reference temporaries.
"""
from pathlib import Path

data = Path('nodes.wasm').read_bytes()
def need(ok):
    if not ok:
        raise ValueError("unsupported input, use the bundled nodes.wasm")
def leb(n):
    out = []
    while n >= 128:
        out.append((n&127)|128)
        n >>= 7
    return bytes(out+[n])
def read(buf, p):
    n=shift=0
    while True:
        b=buf[p]; p+=1
        n|=(b&127)<<shift
        if b<128: return n,p
        shift+=7
def vec(blob):
    return leb(len(blob))+blob
def sec(n, blob):
    return bytes([n])+vec(blob)
def host(name, sig):
    return vec(b'heap')+vec(name.encode())+bytes([0,sig])
h=bytes.fromhex
def call(i):
    return bytes([0x10,i])

def lower_body(body):
    need(body[:6]==h('02 02 63 00 01 7f'))
    out=bytearray(h('01 03 7f')) # three i32 locals
    pos=6
    while pos < len(body):
        op=body[pos];pos+=1
        if op==0xfb:
            code,pos=read(body,pos)
            ty,pos=read(body,pos)
            need(ty==0)
            if code==0: # struct.new
                out+=call(1)
            else:
                field,pos=read(body,pos)
                function={(5,1):2,(2,0):3,(2,1):4}.get((code,field))
                need(function is not None)
                out+=call(function)
        elif op==0xd0: # ref.null none
            need(body[pos]==0x71);pos+=1
            out+=h('41 00')
        elif op in (0x20,0x21,0x41,0x10): # local.get, local.set, i32.const or call
            imm=body[pos];pos+=1;need(imm<64)
            if op==0x21 and imm in (2,3):
                # Write to the Go root before changing the native local's slot number.
                out+=bytes([0x41,imm-1])+call(5)
            if op==0x10:
                need(imm in (0,1))
                if imm==1: imm=6 # new index of burn
            out+=bytes([op,imm])
        elif op in (0x00,0x04,0x40,0x0b,0x4c,0x6a):
            out.append(op)
        else:
            raise ValueError(f'unsupported opcode {op:x}')
    return bytes(out)

need(data[:8]==h('0061736d01000000'))
sections={}
p=8
while p<len(data):
    sid=data[p];size,p=read(data,p+1)
    sections[sid]=data[p:p+size];p+=size
need(list(sections)==[1,2,3,6,7,10])
types,imports,funcs,globals_,exports,code=sections.values()
need(types==h('03 5f 02 7f 00 63 00 01 60 01 7f 00 60 02 7f 7f 01 7f'))
need(imports==b'\x01'+vec(b'env')+vec(b'phase')+h('00 01'))
need(funcs==h('02 01 02') and exports.endswith(vec(b'probe')+h('00 02')))
need(code[0]==2)
sz,p=read(code,1)
burn=code[p:p+sz]
sz,p=read(code,p+sz)
need(p+sz==len(code))
body=lower_body(code[p:])
types=h('05 60 00 00')+types[8:]+h('60 02 7f 7f 00 60 01 7f 01 7f')
imports=bytes([6])+imports[1:]+host('new',2)+host('link',3)+host('value',4)+host('next',4)+host('put',2)
result=data[:8]+sec(1,types)+sec(2,imports)+sec(3,funcs)+sec(6,globals_)+sec(7,exports[:-1]+b'\x07')+sec(10,b'\x02'+vec(burn)+vec(body))
Path('lowered.wasm').write_bytes(result)
print(f'nodes.wasm {len(data)} bytes -> lowered.wasm {len(result)} bytes')
