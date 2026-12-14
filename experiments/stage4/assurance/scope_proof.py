"""Attach only additional definitions to the scoped models for unresolved obligations."""
from pathlib import Path
import json
import sys
from compact import read, require, sha
from proofs import extras
from routes import queries


def prepare(root, dest):
    dest.mkdir()
    index=read(root/"scope2/index.json")
    plan={}
    for k,item in index.items():
        src = root/"scope2"/(k+".smv")
        raw = read(root/"scope2-raw"/k/"result.json")
        require(raw["model"]==sha(src)==item["sha256"],k)
        missing=[name for name in item["queries"] if raw["answers"][name] is None]
        if not missing:
            continue
        extra=extras(k)
        aux=queries(read(root/"scope2"/k/"model.smv.map.json"),k)
        helpers="".join(f"  {name} := {aux[name]};\n" for name in ("q_chosen","q_producer"))
        expr=" | ".join("("+v+")" for v in missing+extra)
        target=dest/(k+".smv")
        target.write_text(src.read_text()+"\nDEFINE\n"+helpers+f"  obligation := {expr};\n")
        plan[k]=dict(original=item["sha256"],query=missing,extra=extra,model=sha(target))
    (dest/"proofs.json").write_text(json.dumps(plan,indent=2)+"\n")


if __name__=="__main__":
    prepare(*(Path(x).resolve() for x in sys.argv[1:]))
