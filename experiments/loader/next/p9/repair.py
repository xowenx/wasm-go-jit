"""Generate only an overlay. A positive cleanup receipt is required to refund."""


def prepare(base, src, host, one, put, faults):
    def read(path):
        return (base / path).read_text()

    put(
        "compile/host.go",
        one(host, 'case "p6":', 'case "p9":runP9()\ncase "direct":rawProbe()\ncase "p6":'),
    )
    ld = read("labloader/link/ld.go")
    sig = (
        "func Load(linker *Linker, symPtr map[string]uintptr) (codeModule *CodeModule, err error) {"
    )
    ld = one(
        ld,
        sig,
        """type Receipt struct {
        Code, Data uintptr
        Cleared bool
        Retained *CodeModule
    }
    """
        + sig
        + """
        return LoadTracked(linker, symPtr, new(Receipt))
    }
    func LoadTracked(linker *Linker, symPtr map[string]uintptr, r *Receipt) (codeModule *CodeModule, err error) {
        *r=Receipt{Cleared:true} // Still nothing allocated.
    """,
    )
    ld = one(
        ld,
        "codeSeg.codeByte = codeByte",
        """r.Cleared=false
        r.Code=uintptr(unsafe.Pointer(&codeByte[0]))
        codeSeg.codeByte = codeByte""",
    )
    ld = one(
        ld,
        """_ = Munmap(codeSeg.codeByte)
		return nil, err""",
        """e:=Munmap(codeSeg.codeByte)
        r.Cleared=e==nil
        return nil,errors.Join(err,e)""",
    )
    ld = one(
        ld,
        "dataSeg.dataByte = dataByte",
        """r.Data=uintptr(unsafe.Pointer(&dataByte[0]))
        dataSeg.dataByte = dataByte""",
    )
    ld = one(
        ld,
        """_ = Munmap(dataSeg.dataByte)
			_ = Munmap(codeSeg.codeByte)
		}""",
        """a,b:=Munmap(dataSeg.dataByte),Munmap(codeSeg.codeByte)
            r.Cleared=a==nil && b==nil
            err=errors.Join(err,a,b)
        } else {
            // Retain even on an error after registration. Never try to unlink.
            r.Retained=retained
        }""",
    )
    ld += "\nfunc LabPin(i int)*CodeModule{return labPermanent[i]}\n"
    if faults:
        ld += "\nvar TestShortUnmap bool\n"
        ld = one(
            ld,
            "a,b:=Munmap(dataSeg.dataByte),Munmap(codeSeg.codeByte)",
            """slice:=dataSeg.dataByte
            if TestShortUnmap {slice=slice[:len(slice)-1]}
            a,b:=Munmap(slice),Munmap(codeSeg.codeByte)""",
        )
    put("labloader/link/ld.go", ld)
    common = read("labloader/common/load.go")
    sig = "func LoadReserved(blob []byte,pkg,entry string,reserve func(int,int) error)(m *link.CodeModule,t0 time.Time,err error){"
    common = one(
        common,
        sig,
        sig
        + """
        return LoadTracked(blob,pkg,entry,reserve,new(link.Receipt))
    }
    func LoadTracked(blob []byte,pkg,entry string,reserve func(int,int) error,r *link.Receipt)(m *link.CodeModule,t0 time.Time,err error){
        *r=link.Receipt{}
    """,
    )
    common = one(common, "m,err=link.Load(l,table)", "m,err=link.LoadTracked(l,table,r)")
    common = common.replace(
        "reserve func(int,int) error", "reserve func(int,int)(func(link.Receipt,error),error)"
    )
    common = one(
        common,
        "if e=reserve(code,data);e!=nil{return nil,t0,e}",
        """finish,e:=reserve(code,data)
        if e!=nil{return nil,t0,e}
        if finish!=nil {defer func(){finish(*r,err)}()}""",
    )
    if faults:
        common += "\nvar TestFault string\n"
        common = one(
            common,
            "m,err=link.LoadTracked(l,table,r)",
            """m,err=link.LoadTracked(l,table,r)
        switch TestFault {
        case "receipt","lostpin": *r=link.Receipt{}
        }
        if TestFault=="registered" || TestFault=="lostpin" {
            Check(err==nil && m!=nil,"expected successful registration")
            return nil,t0,fmt.Errorf("test interruption after registration")
        }""",
        )
    put("labloader/common/load.go", common)
    put("compile/host7.go", one(read("compile/host7.go"), "e.q.charge", "e.q.reserveOnly"))
    put("compile/p9direct.go", (src / "probe.go.txt").read_text())
    put(
        "compile/p9fail.go",
        (src / "faults.go.txt").read_text()
        if faults
        else 'package main\nfunc lostProof(stage string){panic("requires failure overlay")}\n',
    )
    p = read("compile/host6.go")
    p = one(
        p,
        "// Keep slots charged forever once admitted to link.Load, even on later failure.",
        "// Refund only on a confirmed pre-registration cleanup. One writer.",
    )
    p = one(p, "published int", "published int\nquarantine [maxVersions]int\nblocked bool")
    p = one(
        p,
        "if p.used >= maxVersions || p.bytes >= maxMappings {",
        "if p.blocked || p.used >= maxVersions || p.bytes >= maxMappings {",
    )
    p = one(
        p,
        "for _, e := range p.slots[:p.used] {",
        """uncertain,held:=0,0
        for i, e := range p.slots[:p.used] {
            if e==nil {
                Check(p.quarantine[i]>0 && p.blocked,"untracked slot")
                uncertain++
                held+=p.quarantine[i]
                continue
            }
            Check(p.quarantine[i]==0,"double charge")""",
    )
    p = one(
        p,
        "code+data == p.bytes && link.LabCount() == p.used",
        "code+data+held == p.bytes && link.LabCount()+uncertain == p.used",
    )
    p = one(
        p,
        'fmt.Printf("resident stage=',
        """if uncertain>0 {fmt.Printf("quarantine slots=%d bytes=%d blocked=%t\\n",uncertain,held,p.blocked)}
        fmt.Printf("resident stage=""",
    )
    put("compile/host6.go", p)
    put("compile/p9.go", (src / "meter.go.txt").read_text())
    put("compile/p9tests.go", (src / "check.go.txt").read_text())
