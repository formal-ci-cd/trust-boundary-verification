"""Recover which sensitivity controls were used without case or version switches."""
from pathlib import Path
from compact import read, require, sha
import csv
import json
import sys


def infer(m):
    # Pinned single-upload/single-consumer experiment only. This is a consistency check.
    gate,=m["upstream_downloads"]
    obj,=m["objects"]
    require(gate["authenticated"] and gate["candidates"]=={obj["id"]:None},gate)
    require(gate["actions_read"]==gate["modeled_read"],"base contains a grant")
    controls=[]
    if gate["actions_read"]=="FALSE":
        controls.append(dict(kind="upstream_read", job=gate["job"],step=gate["step"],name=gate["name"]))
    else:
        require(gate["actions_read"]=="TRUE","unfixed permissions")
    job=m["ir"]["jobs"][obj["job"]]
    w=m["ir"]["workflows"][job["run"]]
    if any(t["event"] in ("pull_request","pull_request_review") for t in w["triggers"]):
        present={mbr["relative_path"] for mbr in m["members"]}
        candidates={s["file"].removeprefix("/workspace/") for s in m["use_sites"]
                    if s["symbol"] in gate["later_reads"] and s["kind"]=="candidate-module-read"
                    and s["file"].startswith("/workspace/")}
        for name in sorted(candidates-present):
            controls.append(dict(kind="fork_member", job=obj["job"],step=obj["step"],
                                 name=obj["name"],relative=name))
    return controls


def audit(folder,out):
    ledger = []
    rows = list(csv.DictReader((folder/"results.csv").open()))
    direct = [r for r in rows if r["mode"]=="direct-base"]
    require(len(direct)==6,"incomplete base")
    for row in direct:
        root=folder/(row["id"]+".direct-base")
        m=read(root/"model.smv.map.json")
        assumptions=infer(m)
        others=[r for r in rows if r["id"]==row["id"] and r["mode"].startswith("direct-")]
        subsets=set()
        for r in others:
            d=folder/(r["id"]+"."+r["mode"])
            trial=read(d/"model.smv.map.json")
            require(sha(d/"model.smv")==r["model_sha256"],d)
            items=trial.get("artifact_assumptions",[])
            indices=tuple(sorted(assumptions.index(i) for i in items))
            require(len(indices)==len(set(indices)) and indices not in subsets,d)
            subsets.add(indices)
            observed,=trial["upstream_downloads"]
            require(observed["actions_read"]==m["upstream_downloads"][0]["actions_read"],d)
            enabled=any(t["kind"]=="upstream_read" for t in items)
            require(observed["modeled_read"]==("TRUE" if enabled else observed["actions_read"]),d)
        require(len(subsets)==2**len(assumptions),row["id"])
        ledger.append(dict(id=row["id"],read=m["upstream_downloads"][0]["actions_read"],
                           controls=[v["kind"] for v in assumptions],checked_subsets=len(subsets)))
    with out.open("x") as f:
        json.dump(ledger,f,indent=2)
        f.write("\n")
    print(len(ledger),sum(r["checked_subsets"] for r in ledger))


if __name__=="__main__":
    audit(*(Path(p) for p in sys.argv[1:]))
