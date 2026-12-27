from check import *
node=h('5f 01 7f 01')
types=sec(1,phase,empty,node,intfn)
glob=sec(6,h('63 02 01 d0 02 0b'))
create=h('41 15 fb 00 02 24 00')
body2=h('41 2a fb 00 02 21 00 41 01 10 00 41 02 10 00 20 00 fb 02 02 00')
for name,extra in [('owned',b''),('startfail',h('41 2a fb 00 02 21 00 00'))]:
 save(name,magic+types+im+sec(3,u(1),u(3))+glob+sec(7,export('test',2))+h('08 01 01')+sec(10,body(create+extra,h('01 63 02')),body(body2,h('01 63 02'))))
# Slot ownership: callee returns a live parameter as a non-null reference by an explicit return.
# Then an env callback forces GC while the operand stack is its only owner.
slot_types=sec(1,phase,node,sig((h('64 01'),),(h('64 01'),)),intfn)
slot_callee=body(h('20 00 0f'))
slot_caller=body(h('41 2a fb 00 01 10 01 41 01 10 00 fb 02 01 00 41 02 10 00'))
save('slot',magic+slot_types+im+sec(3,u(2),u(3))+sec(7,export('test',2))+sec(10,slot_callee,slot_caller))
# Same value moved to caller by branch to callee exit without reference locals.
br_types=sec(1,phase,node,sig(b'',(h('64 01'),)),intfn)
br_callee=body(h('41 2a fb 00 01 41 01 0d 00'))
br_caller=body(h('10 01 41 01 10 00 fb 02 01 00 41 02 10 00'))
save('branch',magic+br_types+im+sec(3,u(2),u(3))+sec(7,export('test',2))+sec(10,br_callee,br_caller))
