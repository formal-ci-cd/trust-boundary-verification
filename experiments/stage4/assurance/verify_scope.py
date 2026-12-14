"""Check the two independent write scopes and the 10-case ledger."""
import csv
import sys
from pathlib import Path
import tempfile
from audit import evidence, states
from compact import read, sha, require, HERE
import scope_proof, scope


def verify(binary,root,out,tmp):
    scoped=root/"scope2"
    scope.prepare(binary,root,tmp/"scope")
    index=read(scoped/"index.json")
    require(index==read(tmp/"scope/index.json"),"scope models")
    scope_proof.prepare(root,tmp/"extra")
    proofs=read(tmp/"extra/proofs.json")
    plan=read(root/"scope2-raw/plan.json")
    require(plan["index"]==index and sha(HERE/"routes.py")==plan["script"], "trial plan")
    extra=read(root/"scopeproof-raw/plan.json")
    require(proofs==extra["proofs"] and extra["solver"]==plan["solver"] and extra["script"]==sha(HERE/"proofs.py"),"proof plan")
    rows=[]
    for key,meta in index.items():
        m=scoped/(key+".smv")
        require(meta["sha256"]==sha(m),key)
        a,log,metric=evidence(root/"scope2-raw"/key,m,list(meta["queries"]))
        missing=[k for k,v in a.items() if v is None]
        if missing:
            require(missing==proofs[key]["query"],key)
            for algo in ("zigzag","dual"):
                result,_,_=evidence(root/"scopeproof-raw"/(key+"."+algo),tmp/"extra"/(key+".smv"),["obligation"],algo,4)
                require(result=={"obligation":False},key)
            a.update(dict.fromkeys(missing,False))
        mapping=read(tmp/"scope"/key/"model.smv.map.json")
        site,=[s for s in mapping["use_sites"] if s["job"]==3 and s["step"]==7 and s["kind"]=="opaque-may-read"]
        for flag,value in a.items():
            if not value:
                continue
            st,inp=states(log,flag)
            obs=site["scoped_write"]["pull-requests" if flag=="q_pr" else "contents"]
            restored=next(i for i,s in enumerate(st) if s["cache_source_j3_s6"]=="2")
            used=next(i for i,s in enumerate(st) if s[obs]=="TRUE")
            require(restored<used and inp[restored]["choice_j3_s6"]=="2",key)
            require(st[used-1]["pc_j3"]=="s7" and inp[used]["actor"]=="4" and inp[used]["may_read_j3"]=="TRUE",key)
        rows.append(dict(case=key,**a,proved_extra="|".join(missing) or "none",seconds=metric["wall_s"],
                         peak_kib=metric["wait4_maxrss_kib"],model=meta["sha256"]))
    with out.open("x") as f:
        keys=list(dict.fromkeys(k for row in rows for k in row))
        writer=csv.DictWriter(f,keys,restval="NA",lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print("scope",sum(len(r["queries"]) for r in index.values()),"strengthened",sum(len(r["query"]) for r in proofs.values()))


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as t:
        verify(*(Path(p).resolve() for p in sys.argv[1:]),Path(t))
