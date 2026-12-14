"""Replay every result from the raw transcript. Fail on lost rows and unstated differences."""
import csv
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import tarfile
from compact import read, require, sha, HERE
from controls import plan
from matrix import PIN, commands, symbols, decode


def verify(root, name, rows):
    d = root/(name+"-raw")
    meta=read(d/"meta.json")
    require(meta["predictions"]==PIN and meta["script"]==sha(HERE/"matrix.py"),name)
    expected={f'{r["index"]:04}' for r in rows}
    require(expected=={f.name for f in d.iterdir() if f.is_dir()},name)
    with tarfile.open(root/(name+"-models.tgz")) as t:
        models={}
        for entry in t:
            require(entry.isfile() and entry.name not in models,entry.name)
            models[entry.name]=hashlib.sha256(t.extractfile(entry).read()).hexdigest()
        require(set(models)=={n+"/model.smv" for n in expected},name)
    results=[]
    diffs=Counter()
    for record in rows:
        key=f'{record["index"]:04}'
        folder=d/key
        data=read(folder/"result.json")
        mapping=folder/"model.smv.map.json"
        require(data["index"]==record["index"] and data["status"]=="answered" and data["rc"]==0,folder)
        require(data["model"]==models[key+"/model.smv"] and sha(mapping)==data["mapping"],folder)
        require(all(sha(folder/f)==v for f,v in record["inputs"].items()),folder)
        syms=symbols(read(mapping))
        require((folder/"request.txt").read_text()==commands(syms) and sha(folder/"request.txt")==data["request"],folder)
        require(sha(folder/"nusmv.log")==data["log"],folder)
        ans=decode((folder/"nusmv.log").read_text(),syms)
        require(ans==data["answers"] and ans.keys()==record["expected"].keys(),folder)
        wrong=[k for k in ans if ans[k]!=record["expected"][k]]
        require(wrong==data["different"],folder)
        diffs.update(wrong)
        results.append((data["model"],ans,wrong))
    require(read(d/"end.json")==dict(counts={"answered":len(rows)},diffs=dict(diffs)),name)
    return results,dict(meta,conditions=len(rows),checks=sum(len(t[1]) for t in results),
                        mismatch_inputs=sum(bool(t[2]) for t in results),mismatch_cells=sum(diffs.values()),by_probe=dict(diffs))


def audit(root, dest, names):
    rows=read(root/"predictions.json")
    require(sha(root/"predictions.json")==PIN and rows==json.loads(json.dumps(plan())),"predictions")
    batches,summary={},{}
    for name in names:
        batch,report=verify(root,name,rows)
        batches[name]=batch
        summary[name]=report
        print(name,report["conditions"],report["checks"],report["mismatch_inputs"],report["mismatch_cells"],flush=True)
    if len(names)>1:
        before,after=batches[names[0]],batches[names[1]]
        require(all(row["case"][-1]=="remove" or a==b for row,a,b in zip(rows,before,after,strict=True)),"off-axis change")
        require(all(row["case"][-1]=="remove" for row,b in zip(rows,before,strict=True) if b[2]),"other mismatch")
        summary["first_change"]=dict(model=sum(a[0]!=b[0] for a,b in zip(before,after,strict=True)),
            fixed=sum(len(a[2]) for a,b in zip(before,after,strict=True) if not b[2]),
            regressions=sum(len(set(b[2])-set(a[2])) for a,b in zip(before,after,strict=True)))
    if len(names)==3:
        require(batches[names[1]]==batches[names[2]],"final change")
    with dest.open("x") as f:
        json.dump(summary,f,indent=2)
        f.write("\n")


if __name__=="__main__":
    audit(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3:])
