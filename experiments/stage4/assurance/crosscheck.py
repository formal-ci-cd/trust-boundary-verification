"""Supplementary BDD invariants for the same route statements, with full-model SAT initial witnesses."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json
import re
import sys
from compact import read,require,sha


def prepare(root,dest):
    from audit import evidence
    dest.mkdir()
    plan={}
    for folder,raw,predicate,cases in [("routes1","route1-raw","q_joint",
                                        ["59","60","61","62","63","65","66","67-current"]),
                                       ("scope2","scope2-raw","q_contents",["59","64"])]:
        idx=read(root/folder/"index.json")
        for key in cases:
            model=root/folder/(key+".smv")
            prev=root/raw/key
            require(sha(model)==idx[key]["sha256"],key)
            result,_log,_proc=evidence(prev,model,list(idx[key]["queries"]))
            require(predicate in result,key)
            name=key+"-"+predicate
            plan[name]=dict(sha256=sha(model),predicate=predicate,seed_log=sha(prev/"nusmv.log"))
            (dest/(name+".smv")).write_bytes(model.read_bytes())
    (dest/"index.json").write_text(json.dumps(plan,indent=2)+"\n")


def commands(predicate):
    require(predicate in {"q_joint","q_contents"},predicate)
    return ("read_model -i model.smv\nflatten_hierarchy\nencode_variables\necho ENCODED\ngo\necho BUILT\n"
            f'echo LEFT_{predicate}\ncheck_invar -p "!{predicate}"\necho RIGHT_{predicate}\necho COMPLETE\nquit\n')


def decode(text,key):
    s=text.replace("NuSMV > ","")
    if re.search("type error|error:|command not found|undefined identifier|aborting|not built|syntax error",s,re.I):
        return None
    if re.findall(r"^(ENCODED|BUILT|LEFT_\w+|RIGHT_\w+|COMPLETE) *$",s,re.M)!=[
            "ENCODED","BUILT","LEFT_"+key,"RIGHT_"+key,"COMPLETE"]:
        return None
    body=re.search(rf"^LEFT_{key} *$(.*?)^RIGHT_{key} *$",s,re.M|re.S)[1]
    matches=re.findall(rf"^-- invariant !{key} +is (true|false) *$",body,re.M)
    if matches==["true"] and "-> State:" not in body:
        return False
    if matches==["false"] and "-> State: 1.1 <-" in body and re.search(rf"^ +{key} = TRUE *$",body,re.M):
        return True
    return None


def launch(folder,out):
    from xeon import save,SMV,run
    plan=read(folder/"index.json")
    require(len(plan)==10,"different set")
    out.mkdir()
    save(out/"plan.json",dict(trials=plan,script=sha(Path(__file__)),solver=sha(SMV)))
    def one(key):
        d=out/key
        d.mkdir()
        model=d/"model.smv"
        model.write_bytes((folder/(key+".smv")).read_bytes())
        row=plan[key]
        require(sha(model)==row["sha256"],key)
        cmd=commands(row["predicate"])
        proc=run(d,"nusmv",[SMV,"-dynamic","-coi","-int"],43200,cmd)
        log=d/"nusmv.log"
        a=None if proc["rc"] or proc["timeout"] else decode(log.read_text(),row["predicate"])
        status="answered" if a is not None else ("timeout" if proc["timeout"] else "invalid")
        save(d/"result.json",dict(solver=proc,status=status,model=sha(model),log_sha=sha(log),
                                  request_sha=sha(d/"request.txt"),answer=a))
        print(key,status,a,proc["wall_s"],flush=True)
        return key,status
    with ThreadPoolExecutor(max_workers=len(plan)) as pool:
        save(out/"end.json",dict(pool.map(one,sorted(plan))))


if __name__=="__main__":
    {"launch":launch,"prepare":prepare}[sys.argv[1]](*(Path(p).resolve() for p in sys.argv[2:]))
