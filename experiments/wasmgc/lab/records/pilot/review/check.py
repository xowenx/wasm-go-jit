from build import *
f=Path('cases')
def save(name,data): (f/(name+'.wasm')).write_bytes(data)
def fn(name,code,*,ty=None,t=0,ms=b'',loc=(),custom=b''):
 if ty is None: ty=sec(1,sig(b'',h('7f')))
 save(name,magic+ty+custom+sec(3,u(t))+ms+sec(7,export('test',0))+sec(10,body(h(code),*loc)))
empty=sig(b'',b'')
intfn=sig(b'',h('7f'))
phase=sig(h('7f'),b'')
im=sec(2,blob(b'env')+blob(b'phase')+h('0000'))
save('direct',magic+sec(1,phase)+im+sec(7,export('test',0)))
save('wrapped',magic+sec(1,phase,empty)+im+sec(3,u(1))+sec(7,export('test',1))+sec(10,body(h('41 01 10 00'))))
save('startphase',magic+sec(1,phase,empty,h('5f 00'))+im+sec(3,u(1))+h('08 01 01')+sec(10,body(h('fb 00 02 1a 41 01 10 00'))))
for code, name in [('d0 71 d1','nullnone'),('d0 f1 7f d1','paddednullnone'),('d0 f1 ff ff ff 7f d1','longnullnone'),('d0 f1 7f 1a 41 01','paddednulldrop'),('00 d4 1a 41 00','deadrefas'),('00 d4 41 01 6a','deadrefplus'),('00 1b d1','deadselectnull'),('00 1b d4 1a 41 01','deadselectref'),('00 d4','deadrefi32')]: fn(name,code)
for code,name in [('3f 80 00','paddedsize'),('41 00 40 80 00','paddedgrow'),('41 00 28 82 00 00','paddedalign')]:fn(name,code,ms=sec(5,h('00 01')))
for code,name in [('d0 00 fb 00 00 fb 02 01 00 d1','equivref'),('d0 00 fb 00 00 fb 02 02 00 d1','selfvsearlier')]:
 fn(name,code,ty=sec(1,h('5f 01 63 00 00'),h('5f 01 63 01 00'),h('5f 01 63 00 00'),intfn),t=3)
