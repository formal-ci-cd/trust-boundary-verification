"""Only finished checks receive verdicts. Store the latest visible solver message for active runs."""
import csv
from datetime import datetime
import json
from pathlib import Path
import re
import sys
import deep
import paired_depth
from strength import SOLVER
from sensitivity import HERE, require, read, sha
from inspect_long import audit, JST, decode, request
from inspect_results import route


def rows(root, folder):
    stamp = read(folder/"snapshot.json")
    require(0 <= stamp["end"]-stamp["start"] <= 120, "snapshot interval")
    as_of = datetime.fromtimestamp(stamp["end"],JST).isoformat(timespec="seconds")
    with (root/"verified.csv").open() as f:
        refs = {r["condition"]:r["read_with_contents"] for r in csv.DictReader(f)}
    models = {k:sha(root/"sensitivity"/k/"model.smv") for k in deep.SELECTED}
    require(len(stamp["models"])==16, "snapshot size")
    cmd = request(deep.KEYS,deep.DEPTH).replace("-a zigzag ","-a dual -s forward ")
    methods = {k:list(paired_depth.settings(k)) for k in paired_depth.OPTIONS}
    require(read(folder/"deep/plan.json")==dict(models=models,args=["-coi","-int"],request=cmd,solver=SOLVER,
        script=sha(HERE/"deep.py"),design=sha(HERE/"deep.md"),limit=deep.LIMIT),"deep")
    require(read(folder/"paired/plan.json")==dict(models=models,settings=methods,solver=SOLVER,
        script=sha(HERE/"paired_depth.py"),design=sha(HERE/"paired-depth.md"),limit=deep.LIMIT),"paired")
    methods["coi-dual"] = [["-coi","-int"],cmd]
    for k in deep.SELECTED:
        for method, (_,command) in sorted(methods.items()):
            source = "deep/"+k if method=="coi-dual" else "paired/"+k+"."+method
            d = folder/source
            require(stamp["models"][source]==models[k] and command==(d/"request.txt").read_text(),source)
            samples = [json.loads(v) for v in (d/"telemetry.jsonl").read_text().splitlines()]
            require(all(a["seconds"]<b["seconds"] for a,b in zip(samples,samples[1:])),source)
            t = read(d/"progress.json")
            if (d/"result.json").is_file():
                r = audit(d,models[k],command,lambda text:decode(text,deep.KEYS,deep.DEPTH),deep.LIMIT)
                status = r["status"]
                if status=="answered":
                    flag = json.loads(r["answer"])["read_with_contents"]
                    require(str(flag)==refs[k],source)
                    status = "reachable" if flag else "unreachable"
                seconds, peak = r["wall_s"],r["sampled_peak_kib"]
            else:
                require(-5<=stamp["end"]-t["unix"]<=90,source)
                status = "running"
                seconds, peak = t["seconds"],t["sampled_peak_kib"]
            require(samples[0]["seconds"]<1 and abs(samples[-1]["seconds"]-seconds)<=20,source)
            log = (d/"nusmv.log").read_text(errors="replace")
            witness = ""
            producer = ""
            if status=="reachable":
                witness = route(log,root/"sensitivity"/k/"model.smv",projected=method.startswith("coi-"))
                trace = log.split("LEFT_read_with_contents ")[1].split("RIGHT_read_with_contents ")[0]
                producer = "success" if re.search(r"^    outcome_j1_s4 = ",trace,re.M) else "omitted"
            bounds = re.findall(r"no proof or counterexample found with bound (\d+) *\n",log)
            # Same elapsed horizon for the longer runs. Use the last sample before
            # the boundary, never extrapolate the ending RSS from the peak.
            matched = {}
            for hours in (1,2,4):
                limit = hours*3600
                if seconds>=limit:
                    prior = next(v for v in reversed(samples) if v["seconds"]<=limit)
                    require(0<=limit-prior["seconds"]<=20,source)
                    matched[f"h{hours}_peak_kib"] = prior["sampled_peak_kib"]
                    matched[f"h{hours}_sample_s"] = prior["seconds"]
                else:
                    matched[f"h{hours}_peak_kib"] = matched[f"h{hours}_sample_s"] = ""
            yield dict(as_of_jst=as_of,condition=k,method=method,status=status,wall_or_sample_s=seconds,
                       peak_kib=peak,**matched,last_logged_unresolved_bound=bounds[-1] if bounds else "",
                       save_restore_use=witness,producer_outcome=producer,
                       log_sha=sha(d/"nusmv.log"),model=models[k])


def main(root,folder,dest):
    records = list(rows(root,folder))
    with dest.open("x",newline="") as f:
        writer = csv.DictWriter(f,fieldnames=list(records[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
    for status in sorted({r["status"] for r in records}):
        subset = [r for r in records if r["status"]==status]
        print(status,len(subset),max(r["wall_or_sample_s"] for r in subset),
              round(max(r["peak_kib"] for r in subset)/2**20,2))


if __name__=="__main__":
    main(*(Path(p) for p in sys.argv[1:]))
