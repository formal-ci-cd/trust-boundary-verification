"""Test the stated combination of success, cache policy and equality on the fixed seven-workflow input."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sys
import subprocess

from conditions import grid

HERE = Path(__file__).resolve().parent
PLAN = "0359740bb20dcfe1d77ab72d7380db7cf8f686445d9eddb3414f7bdaf36ccf59"
KEYS = ["both_active", "saved_active", "picked", "read_with_contents"]
POLICIES = {"historical": "github-historical-2025", "current": "github-current-2026-11-14"}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def require(ok, msg):
    if not ok:
        raise ValueError(str(msg))


def save(p, obj):
    with p.open("x") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")


def registry():
    path = HERE / "registered.json"
    require(sha(path)==PLAN and read(path)==grid(),"changed conditions")
    return grid()


def build(binary, source, out):
    from compact import SAME_STORE
    from routes import queries, atom
    models = {}
    out.mkdir()
    index = read(source / "index.json")
    for ident, cfg in registry().items():
        key = cfg["case"]
        d = out / ident
        d.mkdir()
        entry = index[key]
        old = source / key
        require(sha(old/"model.smv")==entry["model"] and sha(old/"scenario.json")==entry["scenario"],ident)
        m = read(old/"model.smv.map.json")
        paths = [Path(w["source"]) for w in m["ir"]["workflows"]]
        require(len(paths)==7 and [sha(p) for p in paths]==entry["input_sha"],ident)
        scenario = read(old/"scenario.json")
        require(scenario["operation_outcome"] is True and scenario["cache_policy"]==POLICIES["historical"],ident)
        scenario["cache_policy"] = POLICIES[cfg["policy"]]
        if cfg["outcome"] == "free":
            del scenario["operation_outcome"]
        save(d/"scenario.json",scenario)
        base = d/"base.smv"
        cmd = [binary, "compile", *paths, "--scenario",d/"scenario.json","--trace-write-scope","contents",
               "--trace-cache-sources","--share-cache-guards","--no-job-limit",
               "--composite-sources",SAME_STORE,"--output",base]
        with (d/"compile.log").open("xb") as log:
            subprocess.run(cmd, stdout=log, stderr=log,check=True)
        mapping = read(d/"base.smv.map.json")
        require(len(mapping["objects"])==13 and len(mapping["ir"]["jobs"])==17,ident)
        q = queries(mapping,key)
        site, = [s for s in mapping["use_sites"] if s["job"]==3 and s["step"]==7 and s["kind"]=="opaque-may-read"]
        require(q["q_chosen"]=="cache_source_j3_s6 = 2",ident)
        require([n for n in mapping["variables"] if n.startswith("file_j3_v") and n.endswith("_shared")]==[
            "file_j3_"+atom(mapping["objects"][1]["path"])+"_shared"],ident)
        require(all(mapping["variables"][v]["kind"]=="FROZENVAR" for v in ("version_j1_s4","version_j3_s6")),ident)
        op = "=" if cfg["version"]=="equal" else "!="
        constraint = f"version_j1_s4 {op} version_j3_s6"
        terms = {
            "both_active":f'({q["q_producer"]}) & ({q["q_reader"]})',
            "saved_active":f'({q["q_saved"]}) & ({q["q_reader"]})',
            "picked":q["q_chosen"],
            "read_with_contents":f'({q["q_joint"]}) & {site["scoped_write"]["contents"]}',
        }
        model = d/"model.smv"
        model.write_text(base.read_text()+f"\nINIT {constraint}\nDEFINE\n"+
                         "".join(f"  {k} := {v};\n" for k,v in terms.items()))
        models[ident]=dict(sha256=sha(model),base=sha(base),assumption=constraint,
                           inputs=entry["input_sha"],scenario=sha(d/"scenario.json"),terms=terms)
    for k,row in models.items():
        if k.endswith("-equal"):
            other=models[k.removesuffix("equal")+"different"]
            require(all(row[v]==other[v] for v in ["inputs","base","terms","scenario"]),k)
    save(out/"index.json",dict(plan=PLAN,models=models,compiler=sha(binary),contract=sha(SAME_STORE)))


def launch(source,out):
    from boundary import request,decode
    from xeon import run,SMV
    index=read(source/"index.json")
    require(index["plan"]==PLAN and set(index["models"])==set(registry()),"input grid")
    out.mkdir()
    save(out/"plan.json",dict(index=index,runner=sha(Path(__file__)),solver=sha(SMV),limit=43200))
    def one(k):
        d=out/k
        d.mkdir()
        model=d/"model.smv"
        model.write_bytes((source/k/"model.smv").read_bytes())
        require(sha(model)==index["models"][k]["sha256"],k)
        proc=run(d,"nusmv",[SMV,"-int"],43200,request(KEYS))
        log=d/"nusmv.log"
        ans=None if proc["rc"] or proc["timeout"] else decode(log.read_text(errors="replace"),KEYS)
        state="timeout" if proc["timeout"] else "invalid" if not ans else "inconclusive" if None in ans.values() else "answered"
        save(d/"result.json",dict(model=sha(model),status=state,answers=ans,solver=proc,log_sha=sha(log),
                                  request_sha=sha(d/"request.txt")))
        print(k, state, proc["wall_s"],flush=True)
        return k,state
    with ThreadPoolExecutor(max_workers=len(index["models"])) as pool:
        save(out/"end.json",dict(pool.map(one,sorted(index["models"]))))


if __name__=="__main__":
    {"build":build,"launch":launch}[sys.argv[1]](*(Path(p).resolve() for p in sys.argv[2:]))
