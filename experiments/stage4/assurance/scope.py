"""Re-evaluate authority controls and verify that new terms only observe state."""
import json
from pathlib import Path
import re
import subprocess
import sys
from compact import SAME_STORE, read, require, sha
from routes import queries

SCOPED = re.compile(rb"^(?:  observed_use_\d+_write_\w+ := [^\n]+;|CTLSPEC NAME no_observed_use_\d+_write_\w+ := [^\n]+;)\n",re.M)


def prepare(binary, root, out):
    base=root/"full-context"
    extra=root/"small1"
    idx=read(base/"index.json")
    index={}
    out.mkdir()
    for key,row in idx.items():
        if key=="68":
            continue
        d=out/key
        d.mkdir()
        previous=read(extra/key/"trace.smv.map.json")
        paths=[Path(w["source"]) for w in previous["ir"]["workflows"]]
        require([sha(p) for p in paths]==row["input_sha"],key)
        scenario=base/key/"scenario.json"
        require(sha(scenario)==row["scenario"],key)
        model=d/"model.smv"
        cmd=[binary,"compile",*paths,"--composite-sources",SAME_STORE,"--scenario",scenario,
             "--output",model,"--trace-write-scope","contents","--trace-write-scope","pull-requests",
             "--trace-cache-sources","--no-job-limit","--share-cache-guards"]
        with (d/"compile.log").open("xb") as log:
            subprocess.run(cmd,check=True,stdout=log,stderr=log)
        require(SCOPED.sub(b"",model.read_bytes())==(extra/key/"trace.smv").read_bytes(),key+" model")
        m=read(d/"model.smv.map.json")
        original=queries(m,key)
        site,=[s for s in m["use_sites"] if s["job"]==3 and s["step"]==7 and s["kind"]=="opaque-may-read"]
        fixed=site["scoped_write"]
        for s in m["use_sites"]:
            for v in s.pop("scoped_write").values():
                require(m["properties"].pop("no_"+v)=="AG !"+v,key)
        require(m==previous,key+" mapping")
        # Keep the original witnesses' target, add only the named capability.
        q={k:original[old]+" & "+fixed[scope] for k,old,scope in [
            ("q_contents","q_joint","contents"),("q_pr","q_joint","pull-requests"),
            ("q_later_contents","q_later","contents")]}
        if key=="61":
            q["q_draft_contents"]=original["q_draft_joint"]+" & "+fixed["contents"]
        path=out/(key+".smv")
        path.write_text(model.read_text()+"\nDEFINE\n"+"".join(f"  {k} := {v};\n" for k,v in q.items()))
        index[key]=dict(sha256=sha(path),queries=q)
    (out/"index.json").write_text(json.dumps(index,indent=2)+"\n")


if __name__=="__main__":
    prepare(*(Path(x).resolve() for x in sys.argv[1:]))
