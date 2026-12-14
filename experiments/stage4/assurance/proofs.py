"""Prove previously inconclusive route predicates by a stronger invariant, never by new INITs."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import sys

from compact import read, require, sha
from routes import atom

# A successful proof of AG !(unanswered | auxiliary violation) proves each included negative.
def extras(key):
    no_source = ["object_1_armed", "object_1", "q_chosen"]
    if key=="60":
        return no_source
    if key=="61":
        return ["(pr_draft_r0 & "+v+")" for v in no_source]
    if key=="62":
        return ["q_chosen"]
    if key=="63":
        return ["outcome_j3_s12 = "+atom("success")]
    if key=="65":
        return no_source + ["!fork_r0", "!(pc_j1 in {waiting, skipped, cancelled})", "q_producer"]
    if key in ("66","67-current","67-historical"):
        return ["q_chosen","event_r0 != "+atom("pull_request"), "event_r1 != "+atom("push"),
                "base_branch_r1 != "+atom("main"), "default_branch_r1 != "+atom("main")]
    raise ValueError(key)


def prepare(folder, raw, dest):
    index=read(folder/"index.json")
    dest.mkdir()
    plan={}
    for key,row in index.items():
        r=read(raw/key/"result.json")
        require(r["model"]==row["sha256"]==sha(folder/(key+".smv")),key)
        missing=[q for q in row["queries"] if r["answers"][q] is None]
        if not missing:
            continue
        terms=missing+extras(key)
        addition="\nDEFINE\n  obligation := "+" | ".join("("+v+")" for v in terms)+";\n"
        model=dest/(key+".smv")
        model.write_bytes((folder/(key+".smv")).read_bytes()+addition.encode())
        plan[key]=dict(original=row["sha256"],query=missing,extra=extras(key),model=sha(model))
    (dest/"proofs.json").write_text(json.dumps(plan,indent=2)+"\n")


def launch(folder,out):
    from boundary import request,decode
    from xeon import run,save,SMV
    out.mkdir()
    plan=read(folder/"proofs.json")
    save(out/"plan.json",dict(proofs=plan,solver=sha(SMV),script=sha(Path(__file__))))
    def trial(item):
        k,algo=item
        d=out/(k+"."+algo)
        d.mkdir()
        model=d/"model.smv"
        model.write_bytes((folder/(k+".smv")).read_bytes())
        require(sha(model)==plan[k]["model"],k)
        cmd=request(["obligation"],4)
        if algo=="dual":
            cmd=cmd.replace("-a zigzag ","-a dual -s forward ")
        proc=run(d,"nusmv",[SMV,"-int"],43200,cmd)
        log=d/"nusmv.log"
        ans=None if proc["rc"] or proc["timeout"] else decode(log.read_text(),["obligation"],4)
        status="proved" if ans=={"obligation":False} else "not-proved"
        save(d/"result.json",dict(status=status,solver=proc,answers=ans,model=sha(model),
                                  log_sha=sha(log),request_sha=sha(d/"request.txt")))
        print(k,algo,status,proc["wall_s"],flush=True)
        return d.name,status
    work=[(k,a) for k in plan for a in ("zigzag","dual")]
    with ThreadPoolExecutor(max_workers=len(work)) as pool:
        save(out/"end.json",dict(pool.map(trial,work)))


if __name__=="__main__":
    {"prepare":prepare,"launch":launch}[sys.argv[1]](*(Path(v).resolve() for v in sys.argv[2:]))
