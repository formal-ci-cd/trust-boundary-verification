"""Select distinct byte patterns and duplicate measurements, never labels."""
from concurrent.futures import ThreadPoolExecutor
import csv
import json
from pathlib import Path
import sys

from compact import expand,read,require,sha


def pairs(folder):
    table = list(csv.DictReader((folder/"compact.csv").open()))
    unique = {}
    for r in table:
        if int(r["defines"]):
            unique.setdefault(r["original_sha256"],r["case"])
    require(len(table)==11 and len(unique)==8,"different model population")
    return sorted(unique.values())


def prepare(source, folder, out):
    selected = pairs(folder)
    out.mkdir()
    data={}
    for k in selected:
        raw=(source/k/"model.smv").read_bytes()
        comp=(folder/k/"compact.smv").read_bytes()
        require(expand(comp)[0]==raw,k)
        for form,body in (("plain",raw),("compact",comp)):
            name=k+"-"+form
            p=out/(name+".smv")
            p.write_bytes(body)
            data[name]=sha(p)
    (out/"index.json").write_text(json.dumps(data,indent=2)+"\n")


def measure(folder,out):
    from recheck import trial
    from xeon import save,SMV
    from induction import KEYS
    out.mkdir()
    data=read(folder/"index.json")
    for n,h in data.items():
        require(h==sha(folder/(n+".smv")),n)
    save(out/"plan.json",dict(models=data,replicates=3,solver=sha(SMV),script=sha(Path(__file__))))
    results={}
    def one(name):
        return trial(f"{repeat}-{name}",folder/(name+".smv"),out,"sat",KEYS)
    with ThreadPoolExecutor(max_workers=len(data)) as pool:
        for repeat in range(3):
            sequence=list(data) if repeat%2==0 else list(reversed(data))
            results.update(pool.map(one,sequence))
            save(out/f"round{repeat}.json",results)
    save(out/"end.json",results)


if __name__=="__main__":
    {"prepare":prepare,"measure":measure}[sys.argv[1]](*(Path(s).resolve() for s in sys.argv[2:]))
