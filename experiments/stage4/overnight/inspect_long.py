"""Only completed tasks. Reject truncated proofs, preserve timeouts, retain telemetry separately."""
import csv
from datetime import datetime, timezone, timedelta
from pathlib import Path
import sys
import json
import re
import crosscheck
import safety_only
import deep
import paired_depth
import retry_dual
import induction
from boundary import request, decode
from strength import SOLVER, A
from sensitivity import require, sha, read, HERE

JST = timezone(timedelta(hours=9))


def audit(d, model, cmd, parse, limit, single=False, filename="result.json"):
    row = read(d/filename)
    stat = row["solver"]
    require((sha(model) if isinstance(model,Path) else model)==row["model"] and row["request_sha"]==sha(d/"request.txt")
            and (d/"request.txt").read_text()==cmd and sha(d/"nusmv.log")==row["log_sha"], d)
    text = (d/"nusmv.log").read_text(errors="replace")
    answer = parse(text)
    require(row["answer" if single else "answers"] == answer, d)
    state = row["status"]
    if stat["timeout"]:
        require(state=="timeout" and stat["wall_s"]>=limit and answer is None and stat["rc"]==-9,d)
    else:
        require(stat["rc"]==0 and answer is not None, d)
        unresolved = isinstance(answer,dict) and None in answer.values()
        require(state==("inconclusive" if unresolved else "answered"), d)
    samples = [json.loads(t) for t in (d/"telemetry.jsonl").read_text().splitlines()]
    require(samples[0]["seconds"]<=1 and stat["wall_s"]-20<=samples[-1]["seconds"]<=stat["wall_s"],d)
    final = next(t for t in reversed(samples) if "VmRSS" in t["memory_kib"])
    deadline = datetime.fromtimestamp(samples[0]["unix"]+stat["wall_s"],JST)
    require(max(t["sampled_peak_kib"] or 0 for t in samples)<=stat["sampled_peak_kib"], d)
    marker = final["last"]
    if state=="timeout":
        require(marker in stat["observed_s"] and "COMPLETE" not in stat["observed_s"], d)
    depths = re.findall(r"no proof or counterexample found with bound (\d+)", text)
    return dict(trial=d.name,status=state,answer=json.dumps(answer,sort_keys=True),wall_s=stat["wall_s"],
                last_sample=marker, last_rss_kib=final["memory_kib"]["VmRSS"],
                sampled_peak_kib=stat["sampled_peak_kib"], wait4_peak_kib=stat["wait4_maxrss_kib"],
                last_unresolved_depth=depths[-1] if depths else "",finish_est_jst=deadline.isoformat(timespec="seconds"),
                rc=stat["rc"],model=row["model"],log=row["log_sha"])


def context(old, root):
    raw = root/"context-final-raw"
    plan = read(raw/"plan.json")
    terminal = read(raw/"end.json")
    require(plan["solver"]==SOLVER and plan["launcher"]==sha(A/"recheck.py") and plan["limit"]==43200,raw)
    require(len(terminal)==14 and set(plan["models"])==set(terminal),raw)
    for key in ("60","61","62"):
        name = key+".ctl"
        model = old/"full-context"/key/"model.smv"
        require(plan["models"][name]==sha(model),key)
        result = audit(raw/name,model,safety_only.request(),safety_only.decode,43200)
        require(terminal[name]==result["status"],key)
        yield result


def bdd(old, root):
    raw = root/"bdd-final-raw"
    plan = read(raw/"plan.json")
    index = read(old/"bdd/index.json")
    require(plan==dict(trials=index,solver=SOLVER,script=sha(A/"crosscheck.py")),raw)
    terminal = read(raw/"end.json")
    require(len(terminal)==10 and set(index)==set(terminal),raw)
    for name, cfg in index.items():
        symbol = cfg["predicate"]
        model = old/"bdd"/(name+".smv")
        require(cfg["sha256"]==sha(model),name)
        result = audit(raw/name,model,crosscheck.commands(symbol),lambda t:crosscheck.decode(t,symbol),43200,True)
        require(terminal[name]==result["status"],name)
        if result["status"]=="answered":
            table = "first-audit.csv" if symbol=="q_joint" else "scoped.csv"
            key = name.removesuffix("-"+symbol)
            with (A/"results"/table).open() as f:
                ref, = [r[symbol] for r in csv.DictReader(f) if r["case"]==key]
            require(ref.lower()==result["answer"],key)
        yield result


def secondary(old, root):
    raw = root/"deep-final-raw"
    terminal = read(raw/"end.json")
    source = root/"sensitivity"
    cmd = request(deep.KEYS,deep.DEPTH).replace("-a zigzag ","-a dual -s forward ")
    models = {k:sha(source/k/"model.smv") for k in deep.SELECTED}
    require(read(raw/"plan.json")==dict(models=models,args=["-coi","-int"],request=cmd,solver=SOLVER,
              script=sha(HERE/"deep.py"),design=sha(HERE/"deep.md"),limit=deep.LIMIT),raw)
    require(set(terminal)==set(models),raw)
    with (root/"verified.csv").open() as f:
        refs = {r["condition"]:r["read_with_contents"] for r in csv.DictReader(f)}
    for name in models:
        result = audit(raw/name,source/name/"model.smv",cmd,lambda t:decode(t,deep.KEYS,deep.DEPTH),deep.LIMIT)
        require(terminal[name]==result["status"],name)
        if result["status"]=="answered":
            require(refs[name]==str(json.loads(result["answer"])["read_with_contents"]),name)
        yield result


def retry(old, root):
    raw = root/"retry-final-raw"
    k = retry_dual.KEY
    previous = old/"finished/induction-v2/data/run"/k
    r = read(previous/"run.json")
    require(r["model"]==retry_dual.MODEL and r["status"]=="invalid" and r["solver"]["rc"]==-9
            and not r["solver"]["timeout"] and r["answers"] is None and sha(previous/"nusmv.log")==r["log_sha"],k)
    require(read(raw/"plan.json")==dict(id=k,model=retry_dual.MODEL,solver=SOLVER,request_sha=retry_dual.DIGEST,
            limit=retry_dual.LIMIT,prior_failure=r,prior_summary_sha=sha(previous/"run.json"),
            runner=sha(A/"retry_dual.py")), k)
    cmd = induction.request(128).replace("-a zigzag ","-a dual -s forward ")
    require((previous/"request.txt").read_text()==cmd and sha(previous/"request.txt")==retry_dual.DIGEST,k)
    result = audit(raw/k,retry_dual.MODEL,cmd,lambda t:induction.decode(t,128),retry_dual.LIMIT,filename="run.json")
    with (A.parents[1]/"public-cases/registry/evaluation/induction-results.csv").open() as f:
        ref, = [row for row in csv.DictReader(f) if row["id"]==k]
    require(ref["model_sha"]==retry_dual.MODEL, k)
    for name,flag in zip(induction.KEYS,("explicit","possible"),strict=True):
        value = json.loads(result["answer"])[name]
        if value is not None:
            require(ref[flag]==("reachable" if value else "unreachable"), name)
    yield result


def paired(old,root):
    raw = root/"paired-final-raw"
    terminal = read(raw/"end.json")
    models = {k:sha(root/"sensitivity"/k/"model.smv") for k in deep.SELECTED}
    methods = {k:list(paired_depth.settings(k)) for k in paired_depth.OPTIONS}
    require(read(raw/"plan.json")==dict(script=sha(HERE/"paired_depth.py"),design=sha(HERE/"paired-depth.md"),
                solver=SOLVER,limit=deep.LIMIT,models=models,settings=methods),raw)
    require(set(terminal)=={k+"."+a for k in models for a in methods},raw)
    with (root/"verified.csv").open() as f:
        refs = {r["condition"]:r["read_with_contents"] for r in csv.DictReader(f)}
    for k in models:
        for algo, (_,cmd) in methods.items():
            name = k+"."+algo
            result = audit(raw/name,models[k],cmd,lambda t:decode(t,deep.KEYS,deep.DEPTH),deep.LIMIT)
            require(terminal[name]==result["status"],name)
            if result["status"]=="answered":
                require(refs[k]==str(json.loads(result["answer"])["read_with_contents"]),name)
            yield result


def report(old,root,kind,dest):
    rows = list({"context":context,"bdd":bdd,"deep":secondary,"paired":paired,"retry":retry}[kind](old,root))
    with dest.open("x",newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for r in rows:
        print(r["trial"],r["status"],r["wall_s"],r["last_sample"],round(r["sampled_peak_kib"]/2**20,3))


if __name__=="__main__":
    report(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3],Path(sys.argv[4]))
