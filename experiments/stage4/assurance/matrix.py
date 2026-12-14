"""Offline exhaustive controls. Persist every input, SMV, command and merged log."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import collections
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
from controls import inputs, plan
from compact import sha, require, read

PIN="98d1568b640a3658280a3d4719a8b00b429e0fdf234c7dd5f86263ee11032d76"
BIN=shutil.which("NuSMV")


def symbols(mapping):
    syms={k:k for k in ["transfer","untrusted_transfer","privileged_untrusted_download"]}
    gate,=mapping["upstream_downloads"]
    require(list(gate["candidates"])==["object_0"] and gate["authenticated"],gate)
    for role in ("data","module"):
        s,=[s for s in mapping["use_sites"] if s["kind"]=="candidate-"+role+"-read"]
        require(s["symbol"] in gate["later_reads"] and s["job"]==1 and s["step"]==2,role)
        syms.update({role:s["symbol"],role+"_privileged":s["privileged_symbol"],
                     role+"_direct":s["direct_artifact"]["privileged_symbol"]})
        for scope in ("contents","issues","actions"):
            syms[role+"_"+scope]=s["scoped_write"][scope]
    return syms


def commands(syms):
    lines=["read_model -i model.smv","go","echo FSM","check_fsm","echo SEED","pick_state -v","echo PICKED"]
    for name,symbol in syms.items():
        require(re.fullmatch(r"\w+",symbol),symbol)
        lines.extend(["echo LEFT_"+name,'check_ctlspec -p "AG !'+symbol+'"',"echo RIGHT_"+name])
    return "\n".join(lines+["echo COMPLETE","quit",""])


def decode(raw,syms):
    text=raw.replace("NuSMV > ","")
    require(not re.search(r"error:|type error|not built|unknown command|syntax error|undefined identifier|aborting",text,re.I),"diagnostic")
    marks=re.findall(r"^(FSM|SEED|PICKED|LEFT_\w+|RIGHT_\w+|COMPLETE) *$",text,re.M)
    require(marks==["FSM","SEED","PICKED"]+[f"{p}_{k}" for k in syms for p in ("LEFT","RIGHT")]+["COMPLETE"],"window")
    require("No deadlock state exists" in text.split("FSM \n")[-1].split("SEED \n")[0],"deadlock check")
    require(re.search(r"^SEED *$.*?-> State: 1\.1 <-.*?^PICKED *$",text,re.M|re.S),"initial states")
    answers={}
    for name,symbol in syms.items():
        block=re.search(rf"^LEFT_{name} *$(.*?)^RIGHT_{name} *$",text,re.M|re.S)[1]
        res=re.findall(rf"^-- specification AG !{symbol} +is (true|false) *$",block,re.M)
        require(len(res)==1,name)
        hit=res==["false"]
        require(("-> State:" in block)==hit,name+" trace")
        if hit:
            require(re.search(rf"^ +{symbol} = TRUE *$",block,re.M),name+" witness")
        answers[name]=hit
    require(text.count("-- specification ")==len(answers),"extra output")
    return answers


def run_one(binary,d,row):
    d.mkdir()
    for name,body in inputs(row["case"]).items():
        (d/name).write_text(body)
        require(sha(d/name)==row["inputs"][name],d)
    result=dict(index=row["index"],status="compile")
    try:
        args=[binary,"compile","first.yml","second.yml","--scenario","scenario.json","--output","model.smv"]
        with (d/"compile.log").open("xb") as f:
            subprocess.run(args,cwd=d,check=True,stdout=f,stderr=f)
        mapping=read(d/"model.smv.map.json")
        syms=symbols(mapping)
        require(set(syms)==set(row["expected"]),d)
        request=commands(syms)
        (d/"request.txt").write_text(request)
        result.update(status="running",model=sha(d/"model.smv"),mapping=sha(d/"model.smv.map.json"),
                      request=sha(d/"request.txt"))
        start=time.monotonic()
        with (d/"nusmv.log").open("xb") as f:
            proc=subprocess.run([BIN,"-dynamic","-int"],cwd=d,input=request.encode(),timeout=43200,stdout=f,stderr=f)
        result.update(seconds=round(time.monotonic()-start,3),rc=proc.returncode,log=sha(d/"nusmv.log"))
        require(proc.returncode==0,"return code")
        a=decode((d/"nusmv.log").read_text(errors="replace"),syms)
        result.update(answers=a,status="answered",different=[k for k in a if a[k]!=row["expected"][k]])
    except subprocess.TimeoutExpired:
        result["status"]="timeout"
    except (ValueError,KeyError,subprocess.CalledProcessError) as err:
        result.update(status="invalid",reason=str(err))
    (d/"result.json").write_text(json.dumps(result,indent=2)+"\n")
    return result


def main(binary,expected,out):
    require(sha(expected)==PIN,"prediction digest")
    rows=read(expected)
    require(len(rows)==1728 and json.loads(json.dumps(plan()))==rows,"prediction body")
    out.mkdir()
    (out/"meta.json").write_text(json.dumps(dict(solver=sha(Path(BIN)),binary=sha(binary),
       predictions=sha(expected),script=sha(Path(__file__))),indent=2))
    # Each independent block of 16 location/content/transfer variants is a worker.
    def block(i):
        return [run_one(binary,out/f'{row["index"]:04}',row) for row in rows[i:i+16]]
    starts=range(0,len(rows),16)
    with ThreadPoolExecutor(max_workers=len(starts)) as pool:
        records=[r for group in pool.map(block,starts) for r in group]
    counts=collections.Counter(r["status"] for r in records)
    diffs=collections.Counter(k for r in records for k in r.get("different",[]))
    (out/"end.json").write_text(json.dumps(dict(counts=counts,diffs=diffs),indent=2))
    print(counts,diffs,flush=True)
    require(counts["answered"]==len(rows),"incomplete")


if __name__=="__main__":
    main(*(Path(p).resolve() for p in sys.argv[1:]))
