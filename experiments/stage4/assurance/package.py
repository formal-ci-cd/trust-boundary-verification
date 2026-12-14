"""Prepare only synthetic/frozen SMVs or the tracked compiler for a fresh offline XEON run."""
import hashlib
import io
from pathlib import Path
import subprocess
import sys
import tarfile
from compact import HERE, require

ROOT=HERE.parents[2]


def prepare(stage,root,dest):
    files={}
    if stage in {"context","routes","proofs","scope","scopeproof","pairs","bdd"}:
        for p in ("compact.py","recheck.py","launch.sh"):
            files[p]=HERE/p
        if stage=="context":
            base="full-context"
            files[base+"/index.json"]=root/base/"index.json"
            for model in (root/base).glob("*/model.smv"):
                files[str(model.relative_to(root))]=model
        else:
            subset={"routes":"routes1","proofs":"proofs1","scope":"scope2",
                    "scopeproof":"scopeproof","pairs":"pairs1","bdd":"bdd"}[stage]
            section={"scope":"routes","scopeproof":"proofs"}.get(stage,stage)
            scripts={"routes":["routes"],"proofs":["routes","proofs"],
                     "pairs":["paired"],"bdd":["crosscheck"]}
            for script in scripts[section]:
                files[script+".py"]=HERE/(script+".py")
            for model in (root/subset).glob("*.smv"):
                files[section+"/"+model.name]=model
            index="proofs.json" if section=="proofs" else "index.json"
            files[section+"/"+index]=root/subset/index
    elif stage=="matrix":
        for name in subprocess.check_output(["git","ls-files","Cargo.lock","Cargo.toml","src","assets"],
                                            text=True,cwd=ROOT).splitlines():
            files[name]=ROOT/name
        files.update({"launch.sh":HERE/"launch-matrix.sh","predictions.json":root/"predictions.json"})
        for p in ("controls.py","matrix.py","compact.py"):
            files[p]=HERE/p
    else:
        raise ValueError(stage)
    require(all(f.is_file() and not f.is_symlink() for f in files.values()),"missing/nonregular input")
    with tarfile.open(dest,"x:gz") as tar:
        def add(name,content):
            item=tarfile.TarInfo(name)
            item.size=len(content)
            tar.addfile(item,io.BytesIO(content))
        hashes=[]
        for name,p in sorted(files.items()):
            data=p.read_bytes()
            add("source/"+name,data)
            hashes.append(hashlib.sha256(data).hexdigest()+"  source/"+name+"\n")
        add("inputs.sha256","".join(hashes).encode())


if __name__=="__main__":
    prepare(sys.argv[1],Path(sys.argv[2]),Path(sys.argv[3]))
