"""Matched wall/CPU/peak RSS observations, requiring both verdicts for each pair."""
import csv
import statistics
import sys
from pathlib import Path
from compact import read, require, sha, HERE, expand
from audit import evidence, induction
from paired import pairs


def audit(root,output):
    d=root/"pairs1-raw"
    index=read(d/"plan.json")
    names=pairs(root/"small1")
    jobs={f"{r}-{k}-{form}" for k in names for form in ("plain","compact") for r in range(3)}
    require(set(jobs)==set(read(d/"end.json")) and index["replicates"]==3 and
            index["script"]==sha(HERE/"paired.py") and len(index["models"])==16,"pairing")
    rows=[]
    for k in names:
        prev=root/"full-context"/k/"model.smv"
        ref=evidence(root/"context1-raw"/(k+".sat"),prev,induction.KEYS)[0]
        src=root/"small1"/k/"compact.smv"
        require(expand(src.read_bytes())[0]==prev.read_bytes(),k)
        for r in range(3):
            row=dict(case=k,repeat=r)
            for form,model in [("plain",prev),("compact",src)]:
                n=f"{k}-{form}"
                require(index["models"][n]==sha(model),n)
                ans,_,m=evidence(d/f"{r}-{n}",model,induction.KEYS)
                require(ans==ref and None not in ans.values(),n)
                row[form+"_wall_s"]=m["wall_s"]
                row[form+"_cpu_s"]=round(m["user_s"]+m["system_s"],5)
                row[form+"_kib"]=m["wait4_maxrss_kib"]
            rows.append(row)
    with output.open("x") as f:
        w=csv.DictWriter(f,rows[0],lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    for metric in ("wall_s","cpu_s","kib"):
        ratios=[]
        for k in names:
            ratios.append(statistics.median(r["compact_"+metric]/r["plain_"+metric] for r in rows if r["case"]==k))
        print(metric, "median, min, max", *(round(v,4) for v in (statistics.median(ratios),min(ratios),max(ratios))))
        for form in ("plain","compact"):
            values=[r[form+"_"+metric] for r in rows]
            print(form, min(values),max(values))


if __name__=="__main__":
    audit(*(Path(v).resolve() for v in sys.argv[1:]))
